extends Reference
# The zero-sum matrix solver the search uses (yomibench search.solve_both / exploitability and
# bots._certified_full): alternating regret matching+ with linear averaging, run once with each side moving first
# and averaged, repeated with doubled iterations until both sides' best-reply gain is within the tolerance.
# Payoffs are the row player's (P1's) values. Arithmetic follows the Python reference step for step in doubles,
# including Python's float sum (compensated, Neumaier), so results are the same numbers.
#
#   var r = Nash.new().certified_full(matrix, 2000, 1e-3)   # [row mix, column mix, row's guaranteed value]

const MAX_ITERATIONS = 128000


# Python 3.12+ sum() of floats (Neumaier compensated summation).
func psum(xs):
	var f = 0.0
	var c = 0.0
	for x in xs:
		var t = f + x
		if abs(f) >= abs(x):
			c += (f - t) + x
		else:
			c += (x - t) + f
		f = t
	if c != 0.0 and not is_inf(c) and not is_nan(c):
		f += c
	return f


# One alternating regret matching+ run, row player first. Hot loop: the sums are psum's steps inlined (finite
# check as c - c == 0), abs by sign tests, integer for-loops, the payoff also kept transposed.
func _alternating(payoff, iterations):
	var rows = payoff.size()
	var cols = payoff[0].size()
	var pt = []
	for j in cols:
		var col = []
		col.resize(rows)
		for i in rows:
			col[i] = payoff[i][j]
		pt.append(col)
	var regret_r = []
	var regret_c = []
	var avg_r = []
	var avg_c = []
	var sr = []
	var sc = []
	regret_r.resize(rows)
	avg_r.resize(rows)
	sr.resize(rows)
	regret_c.resize(cols)
	avg_c.resize(cols)
	sc.resize(cols)
	for i in rows:
		regret_r[i] = 0.0
		avg_r[i] = 0.0
	for j in cols:
		regret_c[j] = 0.0
		avg_c[j] = 0.0
		sc[j] = 1.0 / cols
	var row_vals = []
	row_vals.resize(rows)
	var col_vals = []
	col_vals.resize(cols)
	var inv_r = 1.0 / rows
	var inv_c = 1.0 / cols
	for t in range(1, iterations + 1):
		for i in rows:
			var pr = payoff[i]
			var f = 0.0
			var c = 0.0
			for j in cols:
				var x = pr[j] * sc[j]
				var s = f + x
				var af = f if f >= 0.0 else -f
				var ax = x if x >= 0.0 else -x
				if af >= ax:
					c += (f - s) + x
				else:
					c += (x - s) + f
				f = s
			if c != 0.0 and c - c == 0.0:
				f += c
			row_vals[i] = f
		_match_into(regret_r, sr, inv_r)
		var ev = 0.0
		var ec = 0.0
		for i in rows:
			var x = sr[i] * row_vals[i]
			var s = ev + x
			var af = ev if ev >= 0.0 else -ev
			var ax = x if x >= 0.0 else -x
			if af >= ax:
				ec += (ev - s) + x
			else:
				ec += (x - s) + ev
			ev = s
		if ec != 0.0 and ec - ec == 0.0:
			ev += ec
		for i in rows:
			var r = regret_r[i] + row_vals[i] - ev
			regret_r[i] = r if r > 0.0 else 0.0
		_match_into(regret_r, sr, inv_r)
		for j in cols:
			var pc = pt[j]
			var f = 0.0
			var c = 0.0
			for i in rows:
				var x = pc[i] * sr[i]
				var s = f + x
				var af = f if f >= 0.0 else -f
				var ax = x if x >= 0.0 else -x
				if af >= ax:
					c += (f - s) + x
				else:
					c += (x - s) + f
				f = s
			if c != 0.0 and c - c == 0.0:
				f += c
			col_vals[j] = -f
		ev = 0.0
		ec = 0.0
		for j in cols:
			var x = sc[j] * col_vals[j]
			var s = ev + x
			var af = ev if ev >= 0.0 else -ev
			var ax = x if x >= 0.0 else -x
			if af >= ax:
				ec += (ev - s) + x
			else:
				ec += (x - s) + ev
			ev = s
		if ec != 0.0 and ec - ec == 0.0:
			ev += ec
		for j in cols:
			var r = regret_c[j] + col_vals[j] - ev
			regret_c[j] = r if r > 0.0 else 0.0
		_match_into(regret_c, sc, inv_c)
		var tf = float(t)
		for i in rows:
			avg_r[i] += tf * sr[i]
		for j in cols:
			avg_c[j] += tf * sc[j]
	var sa = psum(avg_r)
	var sb = psum(avg_c)
	var out_r = []
	var out_c = []
	for a in avg_r:
		out_r.append(a / sa)
	for a in avg_c:
		out_c.append(a / sb)
	return [out_r, out_c]


# _alternating with plain left-to-right sums: about 3x less work, results within rounding of the exact version.
func _alternating_fast(payoff, iterations):
	var rows = payoff.size()
	var cols = payoff[0].size()
	var pt = []
	for j in cols:
		var col = []
		col.resize(rows)
		for i in rows:
			col[i] = payoff[i][j]
		pt.append(col)
	var regret_r = []
	var regret_c = []
	var avg_r = []
	var avg_c = []
	var sr = []
	var sc = []
	regret_r.resize(rows)
	avg_r.resize(rows)
	sr.resize(rows)
	regret_c.resize(cols)
	avg_c.resize(cols)
	sc.resize(cols)
	for i in rows:
		regret_r[i] = 0.0
		avg_r[i] = 0.0
		sr[i] = 1.0 / rows
	for j in cols:
		regret_c[j] = 0.0
		avg_c[j] = 0.0
		sc[j] = 1.0 / cols
	var row_vals = []
	row_vals.resize(rows)
	var inv_r = 1.0 / rows
	var inv_c = 1.0 / cols
	for t in range(1, iterations + 1):
		var ev = 0.0
		for i in rows:
			var pr = payoff[i]
			var f = 0.0
			for j in cols:
				f += pr[j] * sc[j]
			row_vals[i] = f
			ev += sr[i] * f
		var total = 0.0
		for i in rows:
			var r = regret_r[i] + row_vals[i] - ev
			r = r if r > 0.0 else 0.0
			regret_r[i] = r
			total += r
		if total <= 0.0:
			for i in rows:
				sr[i] = inv_r
		else:
			for i in rows:
				sr[i] = regret_r[i] / total
		ev = 0.0
		var cvals = []
		cvals.resize(cols)
		for j in cols:
			var pc = pt[j]
			var f = 0.0
			for i in rows:
				f += pc[i] * sr[i]
			cvals[j] = -f
			ev -= sc[j] * f
		total = 0.0
		for j in cols:
			var r = regret_c[j] + cvals[j] - ev
			r = r if r > 0.0 else 0.0
			regret_c[j] = r
			total += r
		if total <= 0.0:
			for j in cols:
				sc[j] = inv_c
		else:
			for j in cols:
				sc[j] = regret_c[j] / total
		var tf = float(t)
		for i in rows:
			avg_r[i] += tf * sr[i]
		for j in cols:
			avg_c[j] += tf * sc[j]
	var sa = 0.0
	var sb = 0.0
	for a in avg_r:
		sa += a
	for a in avg_c:
		sb += a
	var out_r = []
	var out_c = []
	for a in avg_r:
		out_r.append(a / sa)
	for a in avg_c:
		out_c.append(a / sb)
	return [out_r, out_c]


# _match written into `out` (uniform `inv` = 1 / n when no regret is positive).
func _match_into(regret, out, inv):
	var total = psum(regret)
	var n = regret.size()
	if total <= 0.0:
		for i in n:
			out[i] = inv
	else:
		for i in n:
			out[i] = regret[i] / total


# [row mix, column mix, row's guaranteed value against any column reply].
func solve_both(payoff, iterations, exact = true):
	var rows = payoff.size()
	var cols = payoff[0].size()
	var half = (iterations + 1) / 2
	var a = _alternating(payoff, half) if exact else _alternating_fast(payoff, half)
	var neg_t = []
	for j in range(cols):
		var r = []
		for i in range(rows):
			r.append(-payoff[i][j])
		neg_t.append(r)
	var b = _alternating(neg_t, half) if exact else _alternating_fast(neg_t, half)
	var strategy = []
	var col = []
	for i in range(rows):
		strategy.append((a[0][i] + b[1][i]) / 2)
	for j in range(cols):
		col.append((a[1][j] + b[0][j]) / 2)
	var value = INF
	for j in range(cols):
		var xs = []
		for i in range(rows):
			xs.append(strategy[i] * payoff[i][j])
		var v = psum(xs)
		if v < value:
			value = v
	return [strategy, col, value]


# (row's best-reply gain against col, column's best-reply gain against row).
func exploitability(payoff, row, col):
	var rows = payoff.size()
	var cols = payoff[0].size()
	var xs = []
	for i in range(rows):
		for j in range(cols):
			if row[i] != 0.0 and col[j] != 0.0:
				xs.append(row[i] * col[j] * payoff[i][j])
	var v = psum(xs)
	var best_row = -INF
	for i in range(rows):
		xs = []
		for j in range(cols):
			if col[j] != 0.0:
				xs.append(col[j] * payoff[i][j])
		var s = psum(xs)
		if s > best_row:
			best_row = s
	var best_col = INF
	for j in range(cols):
		xs = []
		for i in range(rows):
			if row[i] != 0.0:
				xs.append(row[i] * payoff[i][j])
		var s = psum(xs)
		if s < best_col:
			best_col = s
	return [best_row - v, v - best_col]


# solve_both with doubled iterations until both exploitabilities are <= tolerance (bots._certified_full); null if
# MAX_ITERATIONS isn't enough (the reference raises). exact = false: plain sums (faster, not bit-identical).
func certified_full(payoff, iterations, tolerance, exact = true):
	var its = max(1, iterations)
	while true:
		var result = solve_both(payoff, its, exact)
		var e = exploitability(payoff, result[0], result[1])
		if max(e[0], e[1]) <= tolerance:
			result.append(its)
			return result
		if its >= MAX_ITERATIONS:
			return null
		its = min(its * 2, MAX_ITERATIONS)
