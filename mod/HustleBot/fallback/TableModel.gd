extends Reference
# A turn's payoff table, mostly guessed. Rows are our moves, columns theirs, values ours in [-1, 1].
#
# The move net gives a first guess of every cell and says which moves resemble each other. Simulating one cell then
# corrects the others by how alike their moves are, and says how sure each cell is (a Gaussian process whose kernel the
# net learned). `pick` returns the unsimulated cell that could change the decision most, so a few dozen simulations
# cover a table of a thousand cells.
#
# Every cell also carries a small bonus for moves the net trusts (`lean`): simulations look one turn ahead, the net has
# seen what a much deeper search prefers, and dozens of moves are often within a hair of each other.
#
# Cells are stored four to a Color: one VM operation moves four of them. Conditioning on a simulated cell adds one row
# of an incremental Cholesky factor over the table.

const SKIP = 0.00005         # factor terms below this change no cell by a noticeable amount
const SUPPORT = 0.02
const GROW = 0.002           # a move joins the solved sub-table when it gains this much
const GROW_STEPS = 8

var nash = null
var n_rows = 0
var n_cols = 0
var n4 = 0
var rank4 = 0
var sv = []                  # variances: product, row, column, constant, noise
var k0 = 0.0
var row_out = []             # the move net's outputs
var col_out = []
var mu = []                  # n_rows * n4 Colors
var vr = []
var obs = []                 # simulated cells in order: {i, j, y, f, ws, d, g}
var seen = {}                # i * 4096 + j -> value
var ku = []                  # columns' u, t, s laid out along the table's columns: rank Arrays of n4 Colors
var kt = []
var ks = []
var lean_r = []
var lean_c = []
var lc = []                  # lean_c, four columns to a Color
var kb_cache = {}
var ka_cache = {}


func _init(nash_, w, k, mine, theirs, lean_mine, lean_theirs):
	nash = nash_
	sv = w["var"]
	rank4 = w.rank / 4
	k0 = k
	col_out = theirs
	n_cols = theirs.size()
	n4 = (n_cols + 3) / 4
	for r in range(w.rank):
		ku.append(_along(2 + (r / 4), r % 4))
		kt.append(_along(2 + rank4 + (r / 4), r % 4))
	ks = _along(0, 1)
	lean_c = lean_theirs
	for c in range(n4):
		var v = Color(0, 0, 0, 0)
		for l in range(4):
			if c * 4 + l < n_cols:
				v[l] = lean_c[c * 4 + l]
		lc.append(v)
	add_rows(mine, lean_mine)


# Output channel `ch` of colour `c4` of every column, four columns to a Color.
func _along(c4, ch):
	var out = []
	for c in range(n4):
		var v = Color(0, 0, 0, 0)
		for l in range(4):
			var j = c * 4 + l
			if j < n_cols:
				v[l] = col_out[j][c4][ch]
		out.append(v)
	return out


func _near(a, b):
	var x = a[0]
	var y = b[0]
	var d2 = (x.b - y.b) * (x.b - y.b) + (x.a - y.a) * (x.a - y.a)
	var e = a[1] - b[1]
	d2 += e.r * e.r + e.g * e.g + e.b * e.b + e.a * e.a
	return exp(-0.5 * d2)


func _kb(j):
	if not kb_cache.has(j):
		var out = []
		var me = col_out[j]
		for c in range(n4):
			var v = Color(0, 0, 0, 0)
			for l in range(4):
				if c * 4 + l < n_cols:
					v[l] = _near(me, col_out[c * 4 + l])
			out.append(v)
		kb_cache[j] = out
	return kb_cache[j]


func _ka(i, r):
	var key = i * 4096 + r
	if not ka_cache.has(key):
		ka_cache[key] = _near(row_out[i], row_out[r])
	return ka_cache[key]


# More of our moves join the table; what the simulated cells say about them is worked out too.
# Call `condition(n, from)` for every n below obs.size() afterwards (it is the slow part, so the search spreads it over
# frames); returns `from`.
func add_rows(outs, leans):
	var from = n_rows
	var ones = Color(1, 1, 1, 1)
	var v0 = ones * (sv[0] + sv[1] + sv[2] + sv[3])
	for x in range(outs.size()):
		var o = outs[x]
		row_out.append(o)
		lean_r.append(leans[x])
		var line = []
		var base = ones * (k0 + o[0].g + leans[x])
		for c in range(n4):
			line.append(base - ks[c] - lc[c])
			vr.append(v0)
		for r in range(rank4 * 4):
			var a = o[2 + (r / 4)][r % 4]
			var b = o[2 + rank4 + (r / 4)][r % 4]
			var t = kt[r]
			var u = ku[r]
			for c in range(n4):
				line[c] += t[c] * a - u[c] * b
		mu += line
	n_rows = row_out.size()
	return from


# The factor row of simulated cell `n` over rows from..to (all: n_rows), and its effect on their mean and variance.
# A cell's rows go in order, in one call or several.
func condition(n, from, to = -1):
	if to < 0:
		to = n_rows
	var o = obs[n]
	var kb = _kb(o.j)
	var f = o.f
	var ones = Color(1, 1, 1, 1)
	for i in range(from, to):
		var ka = _ka(o.i, i)
		var a = sv[0] * ka + sv[2]
		var b = ones * (sv[1] * ka + sv[3])
		for c in range(n4):
			f.append(kb[c] * a + b)
	var lo = from * n4
	var hi = to * n4
	for t in range(n):
		var w = o.ws[t]
		if w < SKIP and w > -SKIP:
			continue
		var g = obs[t].f
		for x in range(lo, hi):
			f[x] -= g[x] * w
	var di = 1.0 / o.d
	var gain = o.g
	for x in range(lo, hi):
		var y = f[x] * di
		f[x] = y
		mu[x] += y * gain
		vr[x] -= y * y


func add(i, j, value):
	var n = begin_add(i, j, value)
	condition(n, 0)
	end_add()


# `add` in steps, for the search to spread over frames: begin_add, condition(n, ...) over all rows, end_add.
func begin_add(i, j, value):
	var y = value + lean_r[i] - lean_c[j]
	var at = i * n4 + (j >> 2)
	var ch = j & 3
	var ws = []
	var c = sv[0] + sv[1] + sv[2] + sv[3]
	for t in range(obs.size()):
		var w = obs[t].f[at][ch]
		ws.append(w)
		c -= w * w
	var d = sqrt(max(c, 0.0) + sv[4])
	obs.append({"i": i, "j": j, "y": y, "f": [], "ws": ws, "d": d, "g": (y - mu[at][ch]) / d})
	seen[i * 4096 + j] = value
	return obs.size() - 1


func end_add():
	# What was simulated stays exactly what it was, whatever later cells say about similar moves.
	for o in obs:
		var x = o.i * n4 + (o.j >> 2)
		mu[x][o.j & 3] = o.y
		vr[x][o.j & 3] = 0.0


func _sd(v):
	return sqrt(v) if v > 0.0 else 0.0


# Expected positive part of a normal with this mean and deviation.
func _gain(m, sd):
	if sd < 1e-6:
		return m if m > 0.0 else 0.0
	var z = m / sd
	return sd * (exp(-0.5 * z * z) * 0.3989423 + z * 0.5 * (1.0 + tanh(0.8 * z * (1.0 + 0.07 * z * z))))


# The cell most worth simulating: a reply that could hurt our mix, or a move of ours that could beat it.
# `own` weighs the second against the first. Returns [i, j, worth], or null when the whole table is simulated.
func pick(p, q, v, own = 1.0):
	var best = null
	var worth = -1.0
	var sup = []
	for i in range(n_rows):
		if p[i] > SUPPORT:
			sup.append(i)
	var pt = []
	var pv = []
	for _c in range(n4):
		pt.append(Color(0, 0, 0, 0))
		pv.append(Color(0, 0, 0, 0))
	for i in sup:
		var w = p[i]
		var at = i * n4
		for c in range(n4):
			pt[c] += mu[at + c] * w
			pv[c] += vr[at + c] * (w * w)
	for j in range(n_cols):
		var c = j >> 2
		var ch = j & 3
		var sc = _sd(pv[c][ch])
		if sc <= 0.0:
			continue
		var e = _gain(v - pt[c][ch], sc)
		if e <= worth:
			continue
		for i in sup:
			var x = e * p[i] * _sd(vr[i * n4 + c][ch]) / sc
			if x > worth and not seen.has(i * 4096 + j):
				worth = x
				best = [i, j, x]
	var csup = []
	for j in range(n_cols):
		if q[j] > SUPPORT:
			csup.append(j)
	for i in range(n_rows):
		var at = i * n4
		var m = -v
		var s2 = 0.0
		for j in csup:
			var w = q[j]
			m += mu[at + (j >> 2)][j & 3] * w
			s2 += vr[at + (j >> 2)][j & 3] * w * w
		var sr = _sd(s2)
		if sr <= 0.0:
			continue
		var e = own * _gain(m, sr)
		if e <= worth:
			continue
		for j in csup:
			var x = e * q[j] * _sd(vr[at + (j >> 2)][j & 3]) / sr
			if x > worth and not seen.has(i * 4096 + j):
				worth = x
				best = [i, j, x]
	if best == null and seen.size() < n_rows * n_cols:
		for i in range(n_rows):
			for j in range(n_cols):
				if not seen.has(i * 4096 + j):
					return [i, j, 0.0]
	return best


# Both sides' mixes on the current table, `beta` deviations against us, by growing a small sub-table from the moves in
# `start` = [rows, columns]. A few small solves: call `grow` until it returns true (one step at a time, so the search
# can spread them over frames), then `mixes`.
func begin(start, beta = 0.0):
	var t = mu
	if beta > 0.0:
		t = []
		for x in range(mu.size()):
			var s = vr[x]
			t.append(mu[x] - Color(_sd(s.r), _sd(s.g), _sd(s.b), _sd(s.a)) * beta)
	return {"tab": t, "r": start[0].duplicate() if not start[0].empty() else [0],
		"c": start[1].duplicate() if not start[1].empty() else [0], "sol": null, "used": null, "steps": 0}


func grow(st, iterations):
	var t = st.tab
	var r = st.r
	var c = st.c
	var pay = []
	for i in r:
		var line = []
		for j in c:
			line.append(t[i * n4 + (j >> 2)][j & 3])
		pay.append(line)
	var sol = nash.solve_both(pay, iterations, false)
	st.sol = sol
	st.used = [r.size(), c.size()]
	st.steps += 1
	if st.steps >= GROW_STEPS:
		return true
	var v = sol[2]
	var bi = -1
	var bv = v + GROW
	for i in range(n_rows):
		var m = 0.0
		for x in range(c.size()):
			m += t[i * n4 + (c[x] >> 2)][c[x] & 3] * sol[1][x]
		if m > bv and not i in r:
			bv = m
			bi = i
	var pt = []
	for _c in range(n4):
		pt.append(Color(0, 0, 0, 0))
	for x in range(r.size()):
		var w = sol[0][x]
		if w > 0.0:
			var at = r[x] * n4
			for y in range(n4):
				pt[y] += t[at + y] * w
	var bj = -1
	bv = v - GROW
	for j in range(n_cols):
		var m = pt[j >> 2][j & 3]
		if m < bv and not j in c:
			bv = m
			bj = j
	if bi >= 0:
		r.append(bi)
	if bj >= 0:
		c.append(bj)
	return bi < 0 and bj < 0


# [our mix, their mix, value]
func mixes(st):
	var p = []
	var q = []
	for _i in range(n_rows):
		p.append(0.0)
	for _j in range(n_cols):
		q.append(0.0)
	for x in range(st.used[0]):
		p[st.r[x]] = st.sol[0][x]
	for x in range(st.used[1]):
		q[st.c[x]] = st.sol[1][x]
	return [p, q, st.sol[2]]


func solve(start, iterations, beta = 0.0):
	var st = begin(start, beta)
	while not grow(st, iterations):
		pass
	return mixes(st)


# What a cell is worth without the bonus, `beta` deviations against us.
func cell(i, j, beta = 0.0):
	var at = i * n4 + (j >> 2)
	return mu[at][j & 3] - lean_r[i] + lean_c[j] - beta * _sd(vr[at][j & 3])
