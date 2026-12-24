extends Reference
# The move net: what the search wants to know about a turn's moves before simulating any of them. From one seat's
# view a move gets
#   pi   how likely good play picks it (a log-probability up to a constant)
#   s, u, t   its worth and its codes: the net's guess of a pair is  k + s(a) - s(b) + u(a).t(b) - t(a).u(b)
#   z    where it sits among the other moves: moves with close z tend to turn out alike
# TableModel.gd builds the guessed payoff table from these and corrects it with every simulation.
#
#   out = relu([h, c, h*c] @ W1 + b1) @ W2 + b2
# h is the state trunk over version 3 features, c the candidate MLP over CAND_NUMS (yomibench
# policy.encode_candidate: world x, mirrored into the seat's view) and the action / data-shape ids. Per state W1 folds
# to (h @ Wa + b1) + c @ (Wb + h * Wc). Standardization is folded into the first layers.
#
#   var net = MoveNet.new(weights_path, features)
#   var ctx = net.begin(state, seat)
#   var out = net.move(ctx, candidate)    # Colors: [pi, s, z0, z1], [z2..z5], u (rank / 4), t (rank / 4)

const DATA_BUCKETS = 16
const EXTRA_FLAGS = ["reverse", "feint", "explode", "pull", "detach", "release", "detonate", "drift", "gun_cancel",
	"hindsight", "input_aerial", "input_grounded", "shift"]
const FACTORS = ["di", "feint", "reverse", "extra_set"]
const N_CAND = 50
const X_COLUMNS = [0, 22, 25]

var w = {}
var vocab = {}
var cvocab = {}
var nn = null
var py = null
var features = null
var known = {}


func _init(path, features_ = null):
	var dir = get_script().resource_path.get_base_dir()
	nn = load(dir + "/Nn.gd").new()
	features = features_ if features_ != null else load(dir + "/Features.gd").new()
	py = features.py
	w = nn.load_weights(path)
	if w == null:
		return
	assert(w.format == "hb-moves-1" and w.features == 3 and w.hidden % 4 == 0 and w.rank % 4 == 0 and w.codes == 6)
	vocab = w.vocab
	cvocab = w.cand_vocab
	for k in ["DI", "release_dir", "prediction"] + EXTRA_FLAGS:
		known[k] = true


# --- candidate encoding (policy.encode_candidate) -----------------------------------------------------------

func _dict_or_empty(v):
	return v if typeof(v) == TYPE_DICTIONARY and not v.empty() else {}


# Every leaf of a candidate's data, hashed by its path (and value, for strings and flags); leaves named x lose
# their sign (policy._data_bag; the same function as PolicyV2's).
func _data_bag(data, out, path):
	data = py.py_value(data)
	match typeof(data):
		TYPE_DICTIONARY:
			var keys = data.keys()
			keys.sort()
			for k in keys:
				_data_bag(data[k], out, path + "/" + py.py_str(k))
		TYPE_BOOL, TYPE_NIL, TYPE_STRING:
			if not (typeof(data) == TYPE_BOOL and not data) and data != null:
				out[py.bucket(path + "=" + py.py_str(data), DATA_BUCKETS)] += 1.0
		TYPE_INT, TYPE_REAL:
			var v = abs(float(data)) if path.ends_with("/x") else float(data)
			out[py.bucket(path, DATA_BUCKETS)] += v / 100.0
		_:
			out[py.bucket(path + ":" + py.type_name(data), DATA_BUCKETS)] += 1.0


func data_key(data):
	data = py.py_value(data)
	if typeof(data) == TYPE_DICTIONARY:
		if data.size() <= 1:
			for k in data:
				return py.py_str(k)
			return ""
		var keys = []
		for k in data:
			keys.append(py.py_str(k))
		keys.sort()
		return PoolStringArray(keys).join(",")
	return py.type_name(data)


# Python `v in (False, None, 0, -1)` (== comparisons: 0.0, -1.0 and False count; "" and {} do not).
func _v1_off(v):
	v = py.py_value(v)
	match typeof(v):
		TYPE_NIL:
			return true
		TYPE_BOOL:
			return not v
		TYPE_INT, TYPE_REAL:
			return v == 0 or v == -1
	return false


# [action name, data shape, CAND_NUMS in world x] for a candidate dict (the mod's Candidates.gd form).
func encode_candidate(c):
	var action = c.get("action", "")
	var data = c.get("data")
	var extra = c.get("extra")
	extra = extra if py.truthy(extra) else {}
	var factors = c.get("factors")
	factors = factors if py.truthy(factors) else {}
	var values = c.get("values")
	values = values if py.truthy(values) else {}
	var md = features.move_data(data)
	var ax = md[0]
	var ay = md[1]
	var aim_len = py.hypot(ax, ay)
	if aim_len != 0.0:
		ax = ax / aim_len
		ay = ay / aim_len
	var nums = [ax, ay, aim_len, md[2], md[3], md[4]]
	var bag = []
	for _k in range(DATA_BUCKETS):
		bag.append(0.0)
	_data_bag(data, bag, "")
	nums += bag
	var di = extra.get("DI")
	di = di if typeof(di) == TYPE_DICTIONARY else {}
	var rd = extra.get("release_dir")
	rd = rd if typeof(rd) == TYPE_DICTIONARY else {}
	var other = 0.0
	for k in extra:
		if not known.has(k) and not _v1_off(extra[k]):
			other += 1.0
	nums += [py.num(di.get("x")), py.num(di.get("y")), py.num(extra.get("prediction", -1)), py.num(rd.get("x")),
		py.num(rd.get("y")), other]
	for f in EXTRA_FLAGS:
		nums.append(1.0 if py.truthy(extra.get(f)) else 0.0)
	nums.append(1.0 if not factors.empty() else 0.0)
	for f in FACTORS:
		nums.append(py.num(factors.get(f, 0)))
	for f in FACTORS:
		nums.append(py.num(values.get(f, 0)))
	return [py.py_str(action), data_key(data), nums]


# --- inference ---------------------------------------------------------------------------------------

func _fold_head(h):
	var n4 = w.ob1.size()
	var base = nn.layer_colors(w.ob1, h, w.wa, n4, 0, n4)
	var wb = w.wb
	var wc = w.wc
	var weff = PoolColorArray()
	weff.resize(wb.size())
	for k in range(h.size()):
		var hk = h[k]
		var row = k * n4
		if hk == 0.0:
			for j in range(n4):
				weff[row + j] = wb[row + j]
		else:
			for j in range(n4):
				weff[row + j] = wb[row + j] + wc[row + j] * hk
	return {"base": base, "weff": weff, "n4": n4}


# The per-state part: the trunk h, its constant k and the head folded with it.
func begin(state, seat):
	var e = features.encode(state, seat, vocab)
	var off = w.semb_off
	var last = w.semb_last
	var cats = e[1]
	var rows = []
	for s in range(cats.size()):
		rows.append(off[s] + min(cats[s], last[s]))
	var h = nn.dense_relu(nn.dense_relu(e[0], w.sw1, w.sb1, w.semb, rows), w.sw2, w.sb2)
	return {"k": nn.dot(h, w.kw) + w.kb, "flip": features.view_flip(state, seat), "o": _fold_head(h)}


func move(ctx, c):
	var e = encode_candidate(c)
	var nums = e[2]
	for i in X_COLUMNS:
		nums[i] = nums[i] * ctx.flip
	var aid = cvocab.action.get(e[0], 0)
	var did = cvocab.dkey.get(e[1], 0)
	var cv = nn.dense_relu(nn.dense_relu(nums, w.cw1, w.cb1, w.cemb, [aid, w.n_action + did]), w.cw2, w.cb2)
	var x = nn.relu(nn.layer_colors(ctx.o.base, cv, ctx.o.weff, ctx.o.n4, 0, ctx.o.n4))
	var m4 = w.ob2.size()
	return nn.layer_colors(w.ob2, x, w.ow2, m4, 0, m4)
