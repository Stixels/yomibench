extends Reference
# Breaks loops: the opponent keeps landing the same line from the same situation.
#
# Nothing here names a move. A loop is "we were in this situation, they opened with X, we lost health cleanly and ended
# up back in this situation". After two in a row the next answer leans on what beats X: a mix against "X again" with
# probability n / (n + 2) and the worst reply otherwise, giving up at most a capped amount against an opponent who
# switches instead. The bookkeeping matches the compiled engine's; the response is priced from the search's own table
# plus a couple of dozen simulations at most.
#
# Reads only turns already played, and forgets everything when a match starts.

const MAX_TURNS = 24
const GAME_ALLOWANCE = 0.80
const ALLOWANCE = [0.0, 0.0, 0.04, 0.08, 0.12]
const ROWS = 16              # our moves priced against the loop
const CHECKS = 8             # extra simulations of the new answer's weak spots
const FAILED = 0.3           # how much worse a move that already lost to this line counts

var open = []
var runs = {}
var spent = 0.0
var note = null
var before = null            # {state, acts} of the last decision


func reset():
	open = []
	runs = {}
	spent = 0.0
	note = null
	before = null


static func _on(v):
	return typeof(v) == TYPE_BOOL and v


static func kind(input):
	var x = input.get("extra")
	return str(input.get("action", "")) + ("|feint" if typeof(x) == TYPE_DICTIONARY and _on(x.get("feint")) else "")


static func situation(state, seat):
	var me = state.players[seat]
	return str(me.state) + "|" + str(bool(me.grounded)) + "|" + str(bool(state.players[1 - seat].grounded))


# A decision point: `state` now, and the `inputs` [P1's, P2's] that led here from the last one (null at the start).
func observe(state, acts, inputs, seat):
	var old = before
	before = {"state": state, "acts": acts}
	if old == null or typeof(inputs) != TYPE_ARRAY or inputs.size() != 2:
		return
	for x in inputs:
		if typeof(x) != TYPE_DICTIONARY:
			open = []
			return
	var them = 1 - seat
	var hp = [old.state.players[0].hp, old.state.players[1].hp]
	var now = [state.players[0].hp, state.players[1].hp]
	if old.acts[0] and old.acts[1]:
		open.append({"key": situation(old.state, seat), "opener": inputs[them], "own": kind(inputs[seat]), "hp": hp,
			"turns": 0, "hit": false, "follow": ""})
	var here = situation(state, seat)
	var keep = []
	for v in open:
		v.turns += 1
		if not v.hit and now[seat] < hp[seat]:
			v.hit = true
			v.follow = kind(inputs[them]) if v.turns > 1 else ""
			if v.turns > 2:
				v.turns = MAX_TURNS + 1    # too many decisions between the opener and the hit to blame the opener
		var stale = v.turns > MAX_TURNS
		if not stale and not (acts[0] and acts[1] and v.key == here):
			keep.append(v)
			continue
		var r = runs.get(v.key)
		if not stale and v.hit and now[seat] < v.hp[seat] and now[them] >= v.hp[them]:
			if r == null or kind(r.opener) != kind(v.opener) or r.follow != v.follow:
				r = {"follow": v.follow, "count": 0, "tried": {}}
			r.opener = v.opener
			r.count += 1
			r.tried[v.own] = true
			runs[v.key] = r
		elif r != null:
			r.count = int(r.count / 2)    # one miss is not the end of it
	open = keep


func forecast(state, seat):
	var r = runs.get(situation(state, seat))
	return r if r != null and r.count >= 2 else null


static func _floor(pay, p):
	var low = INF
	for j in range(pay[0].size()):
		var x = 0.0
		for i in range(p.size()):
			x += p[i] * pay[i][j]
		if x < low:
			low = x
	return low


static func _blend(a, b, t):
	var out = []
	for i in range(a.size()):
		out.append(a[i] + t * (b[i] - a[i]))
	return out


# [best mix, worst-case value it gives up]: against `line` (the loop again) with probability b, else the worst reply,
# pulled back towards `base` until it gives up at most `cap`.
static func answer(nash, pay, line, base, b, cap):
	var t = []
	for i in range(pay.size()):
		var row = []
		for v in pay[i]:
			row.append(b * line[i] + (1.0 - b) * v)
		t.append(row)
	var target = nash.solve_both(t, 600, false)[0]
	var total = 0.0
	for i in range(target.size()):
		if target[i] < 0.001:
			target[i] = 0.0
		total += target[i]
	for i in range(target.size()):
		target[i] /= total
	var held = _floor(pay, base)
	var step = 1.0
	if held - _floor(pay, target) > cap:
		var lo = 0.0
		var hi = 1.0
		for _k in range(20):
			step = 0.5 * (lo + hi)
			if held - _floor(pay, _blend(base, target, step)) > cap:
				hi = step
			else:
				lo = step
		step = lo
	var q = _blend(base, target, step)
	var gain = 0.0
	for i in range(q.size()):
		gain += line[i] * (q[i] - base[i])
	if gain <= 0.000001:
		return [base, 0.0]
	return [q, max(0.0, held - _floor(pay, q))]


# The search's mix `probs` over `rows`, adjusted when the opponent is running a loop here; null otherwise.
func respond_co(search, m, state, seat, rows, theirs, tab, probs, cache, us, counters):
	note = null
	var run = forecast(state, seat)
	if run == null:
		return null
	var cap = min(ALLOWANCE[int(min(run.count, 4))], GAME_ALLOWANCE - spent)
	if cap <= 0.0:
		return null
	# Their opener among the listed replies, the closest version of it; or built, if it is a toggle of a listed move.
	var want = kind(run.opener)
	var hit = null
	var best = -1
	for c in m.cands[1 - seat]:
		if kind(c) == want:
			var score = (2 if search._canon(c.get("data")) == search._canon(run.opener.get("data")) else 0) \
					+ (1 if search._canon(c.get("extra")) == search._canon(run.opener.get("extra")) else 0)
			if score > best:
				best = score
				hit = c
	if hit == null:
		for c in m.cands[1 - seat]:
			if c.get("base") == null and str(c.get("action", "")) == str(run.opener.get("action", "")):
				var x = m.expand(1 - seat, {"candidate": int(c.id), "extra_override": {"feint": want.ends_with("|feint")}})
				if typeof(x) == TYPE_DICTIONARY and x.has("candidate"):
					hit = x.candidate
				break
	if hit == null:
		return null

	# Price our mix, then the most promising move of every other kind.
	var col = -1
	for j in range(theirs.size()):
		if int(theirs[j].id) == int(hit.id):
			col = j
	var order = []
	for i in range(rows.size()):
		var e = 10.0 + probs[i] if probs[i] > 0.01 else 0.0
		if e == 0.0:
			if col >= 0:
				e = tab.cell(i, col)
			else:
				for j in range(theirs.size()):
					e += tab.cell(i, j) / theirs.size()
		order.append([e, i])
	order.sort_custom(search._ByScore, "lt")
	var ids = []
	var kinds = {}
	for o in order:
		var k = kind(rows[o[1]])
		if ids.size() < ROWS and (o[0] >= 5.0 or not kinds.has(k)):
			kinds[k] = true
			ids.append(o[1])
	var line = []
	var pay = []
	var base = []
	var total = 0.0
	for i in ids:
		if search._deadline_hit():
			return null
		var y = search._simulate_co(seat, rows[i], hit, cache, us, counters)
		if y is GDScriptFunctionState:
			y = yield(y, "completed")
		if search.abort:
			return null
		line.append(y)
		var row = []
		for j in range(theirs.size()):
			row.append(tab.cell(i, j, search.CAUTION))
		row.append(y)
		pay.append(row)
		base.append(probs[i])
		total += probs[i]
	if total <= 0.0:
		return null
	for i in range(base.size()):
		base[i] /= total
	if run.follow != "":    # the opener itself does nothing yet: what already failed fails again
		var low = line.min() - FAILED
		for i in range(ids.size()):
			if run.tried.has(kind(rows[ids[i]])):
				line[i] = low
	var b = run.count / (run.count + 2.0)
	var got = answer(search.nash, pay, line, base, b, cap)
	# Check the new answer against the replies that would punish it, once.
	var checks = 0
	for i in range(ids.size()):
		if got[0][i] <= 0.08:
			continue
		var weak = []
		for j in range(theirs.size()):
			weak.append([-pay[i][j], j])
		weak.sort_custom(search._ByScore, "lt")
		for w in weak.slice(0, 1):
			if tab.seen.has(ids[i] * 4096 + w[1]) or checks >= CHECKS or search._deadline_hit():
				continue
			var y = search._simulate_co(seat, rows[ids[i]], theirs[w[1]], cache, us, counters)
			if y is GDScriptFunctionState:
				y = yield(y, "completed")
			if search.abort:
				return null
			pay[i][w[1]] = y
			checks += 1
	if checks > 0:
		got = answer(search.nash, pay, line, base, b, cap)
	spent += got[1]
	var out = []
	for _i in range(rows.size()):
		out.append(0.0)
	var moved = 0.0
	for i in range(ids.size()):
		out[ids[i]] = got[0][i]
		moved += 0.5 * abs(got[0][i] - base[i])
	note = {"count": run.count, "belief": b, "shift": moved, "cost": got[1], "priced": ids.size()}
	return out
