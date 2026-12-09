extends Reference
# The value network (yomibench valuenet.ValueNet, feature version 4): state -> expected result for a seat in
# [-1, 1]. value(state, seat) is ValueNet.batch: (f(seat's view) - f(opponent's view)) / 2, so a seat's value is
# exactly minus the other's, and a finished game (KO, or time up: higher hp wins) has its exact result instead.
# f = tanh(w3 . relu(w2 . relu(first layer) + b2) + b3); the first layer reads version 3's columns and the ext
# block (the weights file has it folded: raw numbers row by row, embeddings as pre-multiplied rows).

var w = {}
var vocab = {}
var nn = null
var features = null
var features_ext = null
var parts = [1, 2, 3, 4, 5]
var n_v3 = 355


func _init(path, features_ = null):
	var dir = get_script().resource_path.get_base_dir()
	nn = load(dir + "/Nn.gd").new()
	features = features_ if features_ != null else load(dir + "/Features.gd").new()
	w = nn.load_weights(path)
	# feature version 4 (with ext block), or 3 (compact v3: no ext block)
	assert(w.format == "wsbot-value-1" and (w.features == 4 or w.features == 3) and (w.hidden % 4 == 0))
	if w.features == 4:
		var ext_path = dir + "/FeaturesExt.gd"
		if File.new().file_exists(ext_path):
			features_ext = load(ext_path).new(features)
		assert(features_ext != null)
	vocab = w.vocab
	parts = w.ext_parts
	n_v3 = w.n_v3_num


# Version 4 features for `seat` (version 3 for a version-3 net): [numbers, ids].
func encode(state, seat):
	var a = features.encode(state, seat, vocab)
	if w.features == 3:
		return a
	var b = features_ext.encode_ext(state, seat, vocab, parts)
	return [a[0] + b[0], a[1] + b[1]]


# The one-view output f from encoded features.
func forward(nums, cats):
	var off = w.emb_off
	var last = w.emb_last
	var rows = []
	for s in range(cats.size()):
		rows.append(off[s] + min(cats[s], last[s]))
	var h1 = nn.dense_relu(nums, w.w1, w.b1, w.emb, rows)
	var h2 = nn.dense_relu(h1, w.w2, w.b2)
	return tanh(nn.dot(h2, w.w3) + w.b3)


# search.terminal_value: the exact result for `seat` if the game is over, else null.
func terminal_value(state, seat):
	var me = state.players[seat]
	var opp = state.players[1 - seat]
	var over_on_time = state.get("time_left", 1) < 0
	if me.hp > 0 and opp.hp > 0 and not over_on_time:
		return null
	if me.hp == opp.hp:
		return 0.0
	return 1.0 if me.hp > opp.hp else -1.0


# A finished preview scored from the game's own result (batch_play.BatchValue.score_arrays): the winner seat (0 or
# 1; null or -1 for none) gets 1, the other -1, no winner 0.
func outcome_value(winner, seat):
	if winner == null or winner < 0:
		return 0.0
	return 1.0 if winner == seat else -1.0


func value(state, seat):
	var t = terminal_value(state, seat)
	if t != null:
		return t
	var a = encode(state, seat)
	var b = encode(state, 1 - seat)
	return (forward(a[0], a[1]) - forward(b[0], b[1])) / 2.0
