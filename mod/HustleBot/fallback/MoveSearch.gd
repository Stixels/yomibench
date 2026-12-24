extends Reference
# The built-in bot's search, made for a few dozen simulations a turn on slow hardware.
#
# A simulated turn costs tens of milliseconds here; the nets cost about one. So the move net (MoveNet.gd) guesses the
# whole payoff table first, and each simulation both settles one cell and corrects the guess for similar moves
# (TableModel.gd). The next cell is always the one most likely to change the decision, so the search can stop after any
# simulation: more time only makes the answer firmer.
#
#   1. score every listed move of both seats; keep the best version of each action, then the best of the rest
#   2. simulate, re-solving both mixes every few cells
#   3. now and then add toggle / DI variants of the moves that look good
#   4. solve cautiously (unsure cells count a little against us), prune the tail, break loops (LoopGuard.gd), draw
#
# Yields between slice checks inside every step so the game stays smooth.

const BURST_ACTIONS = {"Burst": true, "DefensiveBurst": true}
const MIXED_ACTION_FLOOR = 0.02
const MIXED_MAX_DROP = 0.10
const FRESH_COPY_SLICE_US = 1500    # a copy can always start this early in a slice...
const SOLVE_EVERY = 3
const OWN = 3.0                 # finding our own better move counts this much more than finding their counter
const SOLVE_ITERS = 200
const FINAL_ITERS = 800
const CAUTION = 0.5
const LEAN = 0.004             # value of a move per unit of log-probability the net gives it...
const LEAN_FLOOR = -8.0        # ...down to this
const VARIANT_PARENTS = 3
const GUARD_US = 3500000         # kept free for LoopGuard when a loop is on, however slow the device
const MAX_TOGGLES = 14
const MAX_DI = 6
const TABLE_ROWS = 8          # rows built between slice checks
const ADD_ROWS = 16            # rows of the table updated between slice checks

var TABLE = load(get_script().resource_path.get_base_dir() + "/TableModel.gd")

var host = null
var sh = null
var vn = null
var net = null
var nash = null
var guard = null                 # LoopGuard, or null

var max_rows = 32
var max_cols = 64
var max_previews = 128
var min_previews = 48            # the player has locked in: answer once this many are done...
var enough_previews = 64         # ...and either this many
var patience_us = 3000000        # ...or this long has passed since
var passes = [12, 28, 56, 96]        # add variants after this many simulations
var variants = 10
var floor_mixed = true
var temp = 0.0                   # > 0.0: plain value-softmax (Beginner tier)
var sliced_preview = true        # tick-sliced preview for smooth frame pacing
var quiet = true                 # no effects inside simulated turns (same states, verified)
var skip_legal_leaf = true       # skip ghost legal_states(true) on 1-ply leaves (bit-exact verified)
var hard_deadline_us = 0         # optional absolute OS.get_ticks_usec() ceiling

var rng = RandomNumberGenerator.new()
var abort = false
var locked_at = 0
var reserve_us = 0
var copy_us = 0                  # ...and later if what a copy takes on this device still fits


func _init(host_, shadow_, value_net, move_net, nash_, cfg = {}, guard_ = null):
	host = host_
	sh = shadow_
	vn = value_net
	net = move_net
	nash = nash_
	guard = guard_
	for k in cfg:
		if k in self:
			set(k, cfg[k])
	rng.randomize()


func _now():
	return OS.get_ticks_usec()


func _alive():
	return is_instance_valid(sh) and is_instance_valid(sh.m) and is_instance_valid(sh.m.real) and is_instance_valid(sh.m.ghost)


func _cp():
	if host.abort_requested or not _alive():
		abort = true
		return null
	if host.over():
		return host.pause(sh)
	return null


func _deadline_hit():
	return hard_deadline_us > 0 and _now() >= hard_deadline_us


# No time left for the search itself (LoopGuard may still have some).
func _late():
	return hard_deadline_us > 0 and _now() >= hard_deadline_us - reserve_us


func _should_stop(n):
	if n >= max_previews or _late():
		return true
	if not host.get("human_locked"):
		return false
	if locked_at == 0:
		locked_at = _now()
	return n >= enough_previews or (n >= min_previews and _now() - locked_at >= patience_us)


func bases_of(m, seat):
	var out = []
	for c in m.cands[seat]:
		if c.get("base") != null:
			break
		out.append(c)
	return out


class _ByScore:
	static func lt(a, b):
		if a[0] != b[0]:
			return a[0] > b[0]
		return a[1] < b[1]


class _ByDrop:
	static func lt(a, b):
		if a[0] != b[0]:
			return a[0] < b[0]
		if a[1] != b[1]:
			return a[1] > b[1]
		return a[2] < b[2]


# Base-action tail pruning: sum weight by base action, drop groups < 2% up to 10% total share
# (smallest first), always keeping the largest group and exempting Burst / DefensiveBurst.
func floor_mixed_strategy(strategy, actions, floor_v = MIXED_ACTION_FLOOR, max_drop = MIXED_MAX_DROP):
	var n = strategy.size()
	if n == 0 or actions.size() != n or floor_v <= 0.0:
		return strategy
	var groups = {}  # action -> [weight, first_idx]
	var total_all = 0.0
	for k in range(n):
		var p = float(strategy[k])
		if p > 0.0:
			var a = str(actions[k])
			if groups.has(a):
				groups[a][0] += p
			else:
				groups[a] = [p, k]
			total_all += p
	if groups.empty() or total_all <= 0.0:
		return strategy
	var top_a = ""
	var top_w = -1.0
	var top_fi = 1000000
	for a in groups:
		var gw = groups[a][0]
		var gfi = groups[a][1]
		if gw > top_w or (gw == top_w and gfi < top_fi):
			top_w = gw
			top_fi = gfi
			top_a = a
	var thresh = floor_v * total_all - 1e-12
	var droppable = []
	for a in groups:
		var gw = groups[a][0]
		if gw < thresh and a != top_a and not BURST_ACTIONS.has(a):
			droppable.append([gw, groups[a][1], a])
	if droppable.empty():
		return strategy
	droppable.sort_custom(_ByDrop, "lt")
	var drop_set = {}
	var dropped = 0.0
	var drop_cap = max_drop * total_all + 1e-12
	for item in droppable:
		if dropped + item[0] <= drop_cap:
			drop_set[item[2]] = true
			dropped += item[0]
	if drop_set.empty():
		return strategy
	var kept = []
	var tot = 0.0
	for k in range(n):
		var p = float(strategy[k])
		var a = str(actions[k])
		if p > 0.0 and not drop_set.has(a):
			kept.append(p)
			tot += p
		else:
			kept.append(0.0)
	if tot <= 0.0:
		return strategy
	for k in range(n):
		kept[k] /= tot
	return kept


func _sample(probs):
	var x = rng.randf()
	var acc = 0.0
	var last_pos = 0
	for i in range(probs.size()):
		var p = float(probs[i])
		if p > 0.0:
			last_pos = i
			acc += p
			if x <= acc:
				return i
	return last_pos


func _softmax_pick(qs, t_val):
	var mx = qs[0]
	for q in qs:
		if q > mx:
			mx = q
	var ws = []
	var tot = 0.0
	for q in qs:
		var z = (q - mx) / t_val
		if z < -60.0:
			z = -60.0
		var w = exp(z)
		ws.append(w)
		tot += w
	var x = rng.randf() * tot
	var acc = 0.0
	for i in range(ws.size()):
		acc += ws[i]
		if x <= acc:
			return i
	return ws.size() - 1


func _pair_key(id0, id1):
	return str(id0) + ":" + str(id1)


func _canon(v):
	match typeof(v):
		TYPE_DICTIONARY:
			var ks = v.keys()
			ks.sort()
			var parts = PoolStringArray()
			for k in ks:
				parts.append(str(k) + ":" + _canon(v[k]))
			return "{" + parts.join(",") + "}"
		TYPE_ARRAY:
			var parts = PoolStringArray()
			for x in v:
				parts.append(_canon(x))
			return "[" + parts.join(",") + "]"
		TYPE_REAL:
			return str(int(v)) if v == floor(v) else str(v)
		TYPE_NIL:
			return "null"
		_:
			return str(v)


func _content_key(c):
	return str(c.get("action", "")) + "|" + _canon(c.get("data")) + "|" + _canon(c.get("extra"))


func _factor_values(fk, raw_f):
	if typeof(raw_f) == TYPE_BOOL:
		return [true, false] if raw_f else []
	if typeof(raw_f) == TYPE_INT:
		var out = []
		for i in range(raw_f):
			out.append(i)
		return out
	if typeof(raw_f) == TYPE_ARRAY:
		return raw_f
	return []


func _interleave(lists):
	var out = []
	var max_l = 0
	for lst in lists:
		if lst.size() > max_l:
			max_l = lst.size()
	for i in range(max_l):
		for lst in lists:
			if i < lst.size():
				out.append(lst[i])
	return out


# --- moves ------------------------------------------------------------------------------------------------

# The move net's outputs for every move of `list`, in order; fewer if time runs out.
func _score_moves_co(ctx, list, us):
	var t0 = _now()
	var p0 = host.paused_us
	var out = []
	for c in list:
		if not out.empty() and _deadline_hit():
			break
		out.append(net.move(ctx, c))
		var p = _cp()
		if p:
			yield(p, "completed")
		if abort or not _alive():
			abort = true
			return null
	us.policy += _now() - t0 - (host.paused_us - p0)
	return out


func _by_score(outs):
	var order = []
	for i in range(outs.size()):
		order.append([outs[i][0].r, i])
	order.sort_custom(_ByScore, "lt")
	var idx = []
	for e in order:
		idx.append(e[1])
	return idx


# The bonus each listed move gets for how much the net trusts it.
func _leans(outs):
	var top = outs[0][0].r
	for o in outs:
		top = max(top, o[0].r)
	var total = 0.0
	for o in outs:
		total += exp(o[0].r - top)
	total = top + log(total)
	var out = []
	for o in outs:
		out.append(LEAN * max(o[0].r - total, LEAN_FLOOR))
	return out


# Up to `k` of our moves: the best version of every action first (two thirds of the places), then the best of the rest.
func _shortlist(list, outs, k):
	var first = []
	var rest = []
	var seen = {}
	for i in _by_score(outs):
		var a = str(list[i].get("action", ""))
		if seen.has(a) or first.size() * 3 >= k * 2:
			rest.append(i)
		else:
			first.append(i)
		seen[a] = true
	for i in rest:
		if first.size() >= k:
			break
		first.append(i)
	return first.slice(0, k - 1) if first.size() > k else first


# Up to `k` replies: alternately the likeliest and the ones the guessed table says hurt us most.
func _reply_list(outs, danger, k):
	var a = _by_score(outs)
	var b = []
	for j in range(outs.size()):
		b.append([-danger[j], j])
	b.sort_custom(_ByScore, "lt")
	var out = []
	var seen = {}
	for i in range(a.size()):
		for j in [a[i], b[i][1]]:
			if not seen.has(j) and out.size() < k:
				seen[j] = true
				out.append(j)
	return out


# Toggle and DI variants of `parents`, the best few by the move net: [[variant, outputs], ...]. Building one costs a
# fraction of a simulation, so toggles are taken round-robin and DI directions are scored before they are built (DI
# only changes the move's inputs).
func _variants_co(m, seat, ctx, parents, listed, us):
	var t0 = _now()
	var p0 = host.paused_us
	var per_parent = []
	var di_scored = []
	for c in parents:
		var facs = c.get("factors")
		if typeof(facs) != TYPE_DICTIONARY:
			continue
		var base_id = int(c.id) if c.get("base") == null else int(c.base)
		var vals = c.get("values")
		vals = vals.duplicate() if typeof(vals) == TYPE_DICTIONARY else {}
		var specs = []
		for fk in ["extra_set", "feint", "reverse"]:
			if facs.has(fk):
				var cur = vals.get(fk, 0 if fk == "extra_set" else false)
				for fv in _factor_values(fk, facs[fk]):
					if fv != cur:
						var ov = vals.duplicate()
						ov[fk] = fv
						specs.append({"candidate": base_id, "extra_override": ov})
		per_parent.append(specs)
		if facs.has("di") and m.gens[seat].get("di_values") != null:
			for d in range(int(facs["di"])):
				if d == vals.get("di", 0):
					continue
				if _late():
					break
				var v = c.duplicate()
				v.extra = c.extra.duplicate()
				v.extra["DI"] = m.gens[seat].di_values[d]
				v["values"] = vals.duplicate()
				v["values"]["di"] = d
				di_scored.append([net.move(ctx, v)[0].r, di_scored.size(), {"candidate": base_id, "extra_override": v["values"]}])
				var p = _cp()
				if p:
					yield(p, "completed")
				if abort or not _alive():
					abort = true
					return []
	di_scored.sort_custom(_ByScore, "lt")
	var specs = _interleave(per_parent)
	specs.resize(int(min(specs.size(), MAX_TOGGLES)))
	for i in range(min(MAX_DI, di_scored.size())):
		specs.append(di_scored[i][2])
	var out = []
	for spec in specs:
		if _late():
			break
		var r = m.expand(seat, spec)
		if typeof(r) == TYPE_DICTIONARY and r.has("candidate"):
			var key = _content_key(r.candidate)
			if not listed.has(key):
				listed[key] = true
				var o = net.move(ctx, r.candidate)
				out.append([o[0].r, out.size(), r.candidate, o])
		var p = _cp()
		if p:
			yield(p, "completed")
		if abort or not _alive():
			abort = true
			return []
	out.sort_custom(_ByScore, "lt")
	out.resize(int(min(out.size(), variants)))
	us.expand += _now() - t0 - (host.paused_us - p0)
	return out


# Tick-sliced 1-ply preview (starts copy on a fresh slice and skips leaf legal_states(true)).
# One simulated turn with the game's own replay switch on: no particles, sounds or after-images are made for a turn
# nobody sees. The switch belongs to the preview's context, so the game on screen never sees it (Shadow swaps it out
# at every pause).
func _preview_sliced_co(m, id0, id1, us):
	var was = ReplayManager.resimulating
	ReplayManager.resimulating = quiet
	var obs = _run_preview_co(m, id0, id1, us)
	if obs is GDScriptFunctionState:
		obs = yield(obs, "completed")
	if is_instance_valid(sh) and sh.in_ctx:    # after an abort these globals may be the on-screen game's again
		ReplayManager.resimulating = was
	return obs


func _run_preview_co(m, id0, id1, us):
	var into = host.slice_elapsed_us()
	if into > FRESH_COPY_SLICE_US and (copy_us == 0 or into + copy_us > host.slice_us):    # the first is the slowest
		var pf = host.pause(sh)
		if pf:
			yield(pf, "completed")
		if abort or not _alive():
			abort = true
			return null

	var t0 = _now()
	var p0 = host.paused_us
	m._ghost_from_real()
	var t_copy = _now()
	us.copy += t_copy - t0
	copy_us = t_copy - t0 if copy_us == 0 else (3 * copy_us + t_copy - t0) / 4
	var p = _cp()
	if p:
		yield(p, "completed")
	if abort or not _alive():
		abort = true
		return null

	var g = m.ghost
	m._submit(g, m.cands[0][id0], m.cands[1][id1])
	var n_ticks = 0
	var p_sim0 = host.paused_us
	var t_sim0 = _now()
	while not g.is_waiting_on_player() and not g.should_game_end() and n_ticks < m.TICK_CAP:
		g.tick()
		n_ticks += 1
		var pt = _cp()
		if pt:
			yield(pt, "completed")
		if abort or not _alive():
			abort = true
			return null
	us.sim += _now() - t_sim0 - (host.paused_us - p_sim0)

	var ended = g.should_game_end()
	if not ended:
		var t_ob0 = _now()
		m._open_turn_branches(g)
		us.open_br += _now() - t_ob0
		if not skip_legal_leaf:
			var p2 = _cp()
			if p2:
				yield(p2, "completed")
			if abort or not _alive():
				abort = true
				return null
			var t_leg0 = _now()
			var p_leg0 = host.paused_us
			for gn in m.ghost_gens:
				gn.legal_states(true)
				var p3 = _cp()
				if p3:
					yield(p3, "completed")
				if abort or not _alive():
					abort = true
					return null
			us.legal += _now() - t_leg0 - (host.paused_us - p_leg0)

	var p4 = _cp()
	if p4:
		yield(p4, "completed")
	if abort or not _alive():
		abort = true
		return null

	var t_st0 = _now()
	var obs = {
		"done": ended,
		"winner": m._winner(g),
		"state": m._state(g),
	}
	us.state += _now() - t_st0
	us.preview += _now() - t0 - (host.paused_us - p0)
	return obs


func _eval_pair_co(id0, id1, seat, cache, us, counters):
	var key = _pair_key(id0, id1)
	if cache.has(key):
		return cache[key]
	var p = _cp()
	if p:
		yield(p, "completed")
	if abort or not _alive():
		abort = true
		return 0.0
	var obs
	if sliced_preview and vn.w.features == 3:
		obs = _preview_sliced_co(sh.m, id0, id1, us)
		if obs is GDScriptFunctionState:
			obs = yield(obs, "completed")
		if abort or obs == null or not _alive():
			abort = true
			return 0.0
	else:
		var t0 = _now()
		obs = sh.ox.preview([id0, id1]) if sh.ox != null else sh.m.preview_one([id0, id1], false, false)
		us.preview += _now() - t0
	var pv = _cp()
	if pv:
		yield(pv, "completed")
	if abort or not _alive():
		abort = true
		return 0.0
	var tv0 = _now()
	var v
	if obs.done:
		v = vn.outcome_value(obs.winner, seat)
		counters.done += 1
	else:
		v = vn.value(obs.state, seat)
	us.value += _now() - tv0
	counters.previews += 1
	cache[key] = v
	return v


# What our move `a` is worth against their move `b`.
func _simulate_co(seat, a, b, cache, us, counters):
	var i = int(a.id)
	var j = int(b.id)
	return _eval_pair_co(i if seat == 0 else j, j if seat == 0 else i, seat, cache, us, counters)


# --- the decision -----------------------------------------------------------------------------------------

func _support(p):
	var out = []
	for i in range(p.size()):
		if p[i] > 0.02:
			out.append(i)
	return out


# A new TableModel, a few rows at a time, spread over frames; null after an abort.
func _table_co(k0, outs, to, lean, lean_t, us):
	var t0 = _now()
	var p0 = host.paused_us
	var tab = TABLE.new(nash, net.w, k0, outs.slice(0, TABLE_ROWS - 1), to, lean.slice(0, TABLE_ROWS - 1), lean_t)
	for r in range(TABLE_ROWS, outs.size(), TABLE_ROWS):
		var p = _cp()
		if p:
			yield(p, "completed")
		if abort or not _alive():
			abort = true
			return null
		tab.add_rows(outs.slice(r, r + TABLE_ROWS - 1), lean.slice(r, r + TABLE_ROWS - 1))
	us.model += _now() - t0 - (host.paused_us - p0)
	return tab


# TableModel.solve, spread over frames; null after an abort.
func _solve_co(tab, start, iterations, beta, us):
	var t0 = _now()
	var p0 = host.paused_us
	var st = tab.begin(start, beta)
	while not tab.grow(st, iterations):
		var p = _cp()
		if p:
			yield(p, "completed")
		if abort or not _alive():
			abort = true
			return null
	us.solve += _now() - t0 - (host.paused_us - p0)
	return tab.mixes(st)


func _finish(res, counters, us, t_start, p_start, fr_start):
	var t_end = _now()
	res.aborted = abort
	res.previews = counters.previews
	res.previews_done = counters.done
	res.wall_ms = (t_end - t_start) / 1000.0
	res.work_ms = (t_end - t_start - (host.paused_us - p_start)) / 1000.0
	res.frames = host.frames - fr_start
	if is_instance_valid(sh):
		sh.ctx_out()    # does nothing unless this search is still in the shadow's context
	return res


func think_co(seat = 0):
	if not _alive():
		return {"aborted": true, "pick": null, "value": 0.0, "previews": 0}
	sh.ctx_in()
	var m = sh.m
	abort = false
	locked_at = 0
	var t_start = _now()
	var p_start = host.paused_us
	var fr_start = host.frames
	var us = {"policy": 0, "preview": 0, "value": 0, "solve": 0, "model": 0, "expand": 0,
		"copy": 0, "sim": 0, "open_br": 0, "legal": 0, "state": 0}
	var counters = {"previews": 0, "done": 0}
	var mine = bases_of(m, seat)
	var theirs = bases_of(m, 1 - seat)
	var res = {"seat": seat, "aborted": false, "pick": null, "value": 0.0, "previews": 0, "previews_done": 0,
		"n_base": [mine.size(), theirs.size()], "us": us, "wall_ms": 0.0, "work_ms": 0.0, "frames": 0, "loop": null}
	var state = m._state(m.real)
	reserve_us = GUARD_US if guard != null and guard.forecast(state, seat) != null else 0
	if mine.size() <= 1 or theirs.empty():
		res.pick = mine[0] if not mine.empty() else null
		res.value = vn.value(state, seat)
		return _finish(res, counters, us, t_start, p_start, fr_start)

	res.pick = mine[0]

	# 1. Score every move, then keep the ones worth a place in the table.
	var ctx = net.begin(state, seat)
	var ctx_o = net.begin(state, 1 - seat)
	var mo = _score_moves_co(ctx, mine, us)
	if mo is GDScriptFunctionState:
		mo = yield(mo, "completed")
	var to = null
	if not abort:
		to = _score_moves_co(ctx_o, theirs, us)
		if to is GDScriptFunctionState:
			to = yield(to, "completed")
	if abort or mo == null or to == null:
		return _finish(res, counters, us, t_start, p_start, fr_start)
	if _deadline_hit():    # no time for a search: the move the net likes best of those it got to
		res.pick = mine[_by_score(mo)[0]]
		res.value = vn.value(state, seat)
		return _finish(res, counters, us, t_start, p_start, fr_start)
	var listed = {}
	for c in mine:
		listed[_content_key(c)] = true
	var lean_m = _leans(mo)
	var lean_t = _leans(to)
	var rows = []
	var outs = []
	var lean = []
	for i in _shortlist(mine, mo, max_rows):
		rows.append(mine[i])
		outs.append(mo[i])
		lean.append(lean_m[i])
	res.pick = rows[0]
	var tm = 0
	var k0 = ctx.k - ctx_o.k
	if theirs.size() > max_cols:
		var all = _table_co(k0, outs, to, lean, lean_t, us)
		if all is GDScriptFunctionState:
			all = yield(all, "completed")
		if all == null:
			return _finish(res, counters, us, t_start, p_start, fr_start)
		var first = _solve_co(all, [[], []], SOLVE_ITERS, 0.0, us)
		if first is GDScriptFunctionState:
			first = yield(first, "completed")
		if first == null:
			return _finish(res, counters, us, t_start, p_start, fr_start)
		tm = _now()
		var p0 = first[0]
		var danger = []
		for j in range(theirs.size()):
			var d = 0.0
			for i in range(rows.size()):
				if p0[i] > 0.0:
					d += p0[i] * all.cell(i, j)
			danger.append(d)
		var keep = _reply_list(to, danger, max_cols)
		var cs = []
		var co = []
		var cl = []
		for j in keep:
			cs.append(theirs[j])
			co.append(to[j])
			cl.append(lean_t[j])
		theirs = cs
		to = co
		lean_t = cl
		us.model += _now() - tm
		var ps = host.pause(sh)    # two tables in one frame would be a visible hitch on a phone
		if ps:
			yield(ps, "completed")
		if host.abort_requested or not _alive():
			abort = true
			return _finish(res, counters, us, t_start, p_start, fr_start)
	var tab = _table_co(k0, outs, to, lean, lean_t, us)
	if tab is GDScriptFunctionState:
		tab = yield(tab, "completed")
	if tab == null:
		return _finish(res, counters, us, t_start, p_start, fr_start)

	# 2-3. Simulate the most useful cell, over and over.
	var cache = {}
	var start = [[], []]
	var sol = _solve_co(tab, start, SOLVE_ITERS, 0.0, us)
	if sol is GDScriptFunctionState:
		sol = yield(sol, "completed")
	if sol == null:
		return _finish(res, counters, us, t_start, p_start, fr_start)
	var expanded = {}
	var pass_i = 0
	var since = 0
	while not _should_stop(counters.previews):
		if pass_i < passes.size() and counters.previews >= passes[pass_i]:
			pass_i += 1
			sol = _solve_co(tab, start, SOLVE_ITERS, 0.0, us)
			if sol is GDScriptFunctionState:
				sol = yield(sol, "completed")
			if sol == null:
				break
			var parents = _best_parents(sol[0], rows, expanded)
			var vs = _variants_co(m, seat, ctx, parents, listed, us)
			if vs is GDScriptFunctionState:
				vs = yield(vs, "completed")
			if abort:
				break
			var more = []
			var trust = []
			for v in vs:
				var by = 0.0
				for i in range(rows.size()):    # a variant is as trusted as its parent
					var root = rows[i].id if rows[i].get("base") == null else rows[i].base
					if int(root) == int(v[2].base):
						by = tab.lean_r[i]
						break
				rows.append(v[2])
				more.append(v[3])
				trust.append(by)
			if not more.empty() and _late():    # no time to work out what they are worth: leave them out
				rows.resize(tab.n_rows)
				break
			if not more.empty():
				tm = _now()
				var pm = host.paused_us
				var from = tab.add_rows(more, trust)
				for n in range(tab.obs.size()):
					tab.condition(n, from)
					var pn = _cp()
					if pn:
						yield(pn, "completed")
					if abort or not _alive():
						abort = true
						break
				us.model += _now() - tm - (host.paused_us - pm)
				since = SOLVE_EVERY
				if abort:
					break
		if since >= SOLVE_EVERY:
			sol = _solve_co(tab, start, SOLVE_ITERS, 0.0, us)
			if sol is GDScriptFunctionState:
				sol = yield(sol, "completed")
			if sol == null:
				break
			start = [_support(sol[0]), _support(sol[1])]
			since = 0
		if _should_stop(counters.previews):    # building variants and solving took time too
			break
		tm = _now()
		var cell = tab.pick(sol[0], sol[1], sol[2], OWN)
		us.model += _now() - tm
		if cell == null:
			break
		var y = _simulate_co(seat, rows[cell[0]], theirs[cell[1]], cache, us, counters)
		if y is GDScriptFunctionState:
			y = yield(y, "completed")
		if abort or not _alive():
			abort = true
			break
		tm = _now()
		var pa = host.paused_us
		var at = tab.begin_add(cell[0], cell[1], y)
		for r0 in range(0, tab.n_rows, ADD_ROWS):
			tab.condition(at, r0, int(min(r0 + ADD_ROWS, tab.n_rows)))
			var pc = _cp()
			if pc:
				yield(pc, "completed")
			if abort or not _alive():
				abort = true
				break
		if abort:
			break
		tab.end_add()
		us.model += _now() - tm - (host.paused_us - pa)
		since += 1
	if abort or not _alive():
		return _finish(res, counters, us, t_start, p_start, fr_start)

	# 4. The answer.
	var pc = host.pause(sh)
	if pc:
		yield(pc, "completed")
	if host.abort_requested or not _alive():
		abort = true
		return _finish(res, counters, us, t_start, p_start, fr_start)
	sol = _solve_co(tab, start, SOLVE_ITERS if _late() else FINAL_ITERS, CAUTION, us)
	if sol is GDScriptFunctionState:
		sol = yield(sol, "completed")
	if sol == null:
		return _finish(res, counters, us, t_start, p_start, fr_start)
	res.value = sol[2]
	if temp > 0.0:
		var qs = []
		for i in range(rows.size()):
			var e = 0.0
			for j in range(theirs.size()):
				if sol[1][j] > 0.0:
					e += sol[1][j] * tab.cell(i, j, CAUTION)
			qs.append(e)
		res.pick = rows[_softmax_pick(qs, temp)]
		return _finish(res, counters, us, t_start, p_start, fr_start)
	var actions = []
	for c in rows:
		actions.append(str(c.get("action", "")))
	var probs = floor_mixed_strategy(sol[0], actions) if floor_mixed else sol[0]
	if guard != null:
		var g = guard.respond_co(self, m, state, seat, rows, theirs, tab, probs, cache, us, counters)
		if g is GDScriptFunctionState:
			g = yield(g, "completed")
		if not abort and g != null:
			probs = g
			res.loop = guard.note
	if not abort:
		res.pick = rows[_sample(probs)]
	return _finish(res, counters, us, t_start, p_start, fr_start)


func _best_parents(p, rows, expanded):
	var order = []
	for i in range(p.size()):
		if p[i] > 0.05 and not expanded.has(i):
			order.append([p[i], i])
	order.sort_custom(_ByScore, "lt")
	var out = []
	for k in range(min(VARIANT_PARENTS, order.size())):
		expanded[order[k][1]] = true
		out.append(rows[order[k][1]])
	return out
