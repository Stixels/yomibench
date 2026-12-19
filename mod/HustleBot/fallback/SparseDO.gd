extends Reference
# Pure-GDScript Sparse Double-Oracle v3 (`SparseDO.gd`) for HustleBot's built-in fallback.
#
# Calibrated tiers (single 1.56 MB v3 ValueNet + compact PolicyV1 bundle, zero native binaries):
#   - Intermediate: seed_k=4, pool_k=24, min_previews=64, max_previews=128 (anytime deepening while
#     the human thinks, stopping cleanly once human locks in), Support Toggle/DI pass (20 / 10),
#     solve_iters=1000, floor_mixed_strategy (2% floor, 10% cap, Burst exempt).
#   - Casual:       seed_k=4, pool_k=24, max_previews=64, no TDI, temp=0.0, floor_mixed_strategy.
#   - Beginner:     seed_k=4, pool_k=24, max_previews=64, no TDI, temp=0.012 plain value-softmax.
#
# Smooth 60-FPS execution: yields between slice checks inside policy scoring, fresh-slice copy
# starts, individual simulation ticks, candidate expansion, and value evaluation.

const BURST_ACTIONS = {"Burst": true, "DefensiveBurst": true}
const MIXED_ACTION_FLOOR = 0.02
const MIXED_MAX_DROP = 0.10
const FRESH_COPY_SLICE_US = 1500

var host = null
var sh = null
var vn = null
var pol = null
var nash = null

var seed_k = 4
var pool_k = 24
var max_previews = 64
var min_previews = 0             # anytime floor: stops cleanly on human_locked once >= min_previews
var max_rounds = 8
var k_single = 32
var diverse = true
var keep_extra_continue = true
var parry_k = 4
var solve_iters = 1000
var floor_mixed = true
var temp = 0.0                   # > 0.0: plain value-softmax (Beginner tier)
var tdi_budget = 20              # simultaneous-turn post-search Support Toggle/DI preview budget
var tdi_single_budget = 10       # single-player turn post-search Toggle/DI preview budget
var sliced_preview = true        # tick-sliced preview for smooth frame pacing
var skip_legal_leaf = true       # skip ghost legal_states(true) on 1-ply leaves (bit-exact verified)
var hard_deadline_us = 0         # optional absolute OS.get_ticks_usec() ceiling

var rng = RandomNumberGenerator.new()
var abort = false


func _init(host_, shadow_, value_net, policy, nash_, cfg = {}):
	host = host_
	sh = shadow_
	vn = value_net
	pol = policy
	nash = nash_
	seed_k = int(cfg.get("seed_k", 4))
	pool_k = int(cfg.get("pool_k", 24))
	max_previews = int(cfg.get("max_previews", 64))
	min_previews = int(cfg.get("min_previews", 0))
	max_rounds = int(cfg.get("max_rounds", 8))
	k_single = int(cfg.get("k_single", 32))
	diverse = bool(cfg.get("diverse", true))
	keep_extra_continue = bool(cfg.get("keep_extra_continue", true))
	parry_k = int(cfg.get("parry_k", 4))
	solve_iters = int(cfg.get("solve_iters", 1000))
	floor_mixed = bool(cfg.get("floor_mixed", true))
	temp = float(cfg.get("temp", 0.0))
	tdi_budget = int(cfg.get("tdi_budget", 20))
	tdi_single_budget = int(cfg.get("tdi_single_budget", 10))
	sliced_preview = bool(cfg.get("sliced_preview", true))
	skip_legal_leaf = bool(cfg.get("skip_legal_leaf", true))
	hard_deadline_us = int(cfg.get("hard_deadline_us", 0))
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


func _should_stop_anytime(previews_done):
	if _deadline_hit():
		return true
	if min_previews <= 0 or previews_done < min_previews:
		return false
	return host.get("human_locked") == true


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


# Fixed-order PolicyV1 ranking (applied whenever n > seed_k so small/hurt menus never poison seeds):
#   1. Top Continue first
#   2. Diverse distinct-action pass FIRST (protects seed_k from duplicate Parries/Continues)
#   3. Extra Continue hurt-DI variants + extra Parry timings (up to parry_k total)
#   4. Remaining pool slots by raw policy score.
func _rank_co(state, seat, bases, k_want, us, min_rank_n = 0):
	var n = bases.size()
	if n <= 1 or n <= min_rank_n:
		var every = []
		for i in range(n):
			every.append(i)
		return every
	var target_k = min(n, k_want)
	var t0 = _now()
	var p0 = host.paused_us
	var ctx = pol.begin(state, seat)
	var sc = []
	sc.resize(n)
	for i in range(n):
		sc[i] = -1e9
	for i in range(n):
		if i > 0 and _deadline_hit():
			break
		sc[i] = pol.score(ctx, bases[i])
		var p = _cp()
		if p:
			yield(p, "completed")
		if abort or not _alive():
			abort = true
			return null
	var order = []
	for i in range(n):
		order.append([sc[i], i])
	order.sort_custom(_ByScore, "lt")
	var picked = []
	var seen_idx = {}

	# 1. Top Continue first
	for e in order:
		var idx = e[1]
		if str(bases[idx].get("action", "")) == "Continue":
			picked.append(idx)
			seen_idx[idx] = true
			break

	# 2. Action-name diversity pass
	if diverse:
		var seen_act = {}
		for idx in picked:
			seen_act[str(bases[idx].get("action", ""))] = true
		for e in order:
			if picked.size() >= target_k:
				break
			var idx = e[1]
			if seen_idx.has(idx):
				continue
			var act = str(bases[idx].get("action", ""))
			if not seen_act.has(act):
				picked.append(idx)
				seen_idx[idx] = true
				seen_act[act] = true

	# 3. Extra Continue hurt-DI variants & extra Parry timings (after diverse seeds)
	if keep_extra_continue:
		for e in order:
			if picked.size() >= target_k:
				break
			var idx = e[1]
			if not seen_idx.has(idx) and str(bases[idx].get("action", "")) == "Continue":
				picked.append(idx)
				seen_idx[idx] = true

	if parry_k > 1:
		var parry_have = 0
		for idx in picked:
			if str(bases[idx].get("action", "")) == "Parry":
				parry_have += 1
		for e in order:
			if picked.size() >= target_k or parry_have >= parry_k:
				break
			var idx = e[1]
			if not seen_idx.has(idx) and str(bases[idx].get("action", "")) == "Parry":
				picked.append(idx)
				seen_idx[idx] = true
				parry_have += 1

	# 4. Fill remaining slots by raw policy score
	for e in order:
		if picked.size() >= target_k:
			break
		var idx = e[1]
		if not seen_idx.has(idx):
			picked.append(idx)
			seen_idx[idx] = true

	us.policy += _now() - t0 - (host.paused_us - p0)
	return picked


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


# Expand 1-factor toggle/DI variants round-robin across `parents` (toggles prioritized first),
# filtering dedup keys to parent actions only and yielding via _cp() so frame pacing stays smooth.
func _expand_variants_co(m, state, seat, parents, existing_cands, max_variants, us):
	var t0 = _now()
	var p0 = host.paused_us
	var per_p_tog = []
	var per_p_di = []
	var parent_acts = {}
	for c in parents:
		parent_acts[str(c.get("action", ""))] = true
		var ts = []
		var ds = []
		var facs = c.get("factors")
		if typeof(facs) == TYPE_DICTIONARY and not facs.empty():
			var base_id = int(c.id) if c.get("base") == null else int(c.base)
			var vals = c.get("values")
			if typeof(vals) != TYPE_DICTIONARY:
				vals = {}
			for fk in ["extra_set", "feint", "reverse"]:
				if not facs.has(fk):
					continue
				var cur_v = vals.get(fk, 0 if fk == "extra_set" else false)
				for fv in _factor_values(fk, facs[fk]):
					if fv != cur_v:
						var ov = vals.duplicate()
						ov[fk] = fv
						ts.append({"candidate": base_id, "extra_override": ov})
			if facs.has("di"):
				var cur_di = vals.get("di", 0)
				for fv in _factor_values("di", facs["di"]):
					if fv != cur_di:
						var ov = vals.duplicate()
						ov["di"] = fv
						ds.append({"candidate": base_id, "extra_override": ov})
		per_p_tog.append(ts)
		per_p_di.append(ds)

	var tog_specs = _interleave(per_p_tog)
	var di_specs = _interleave(per_p_di)
	if tog_specs.empty() and di_specs.empty():
		return []

	# Build dedup set only for existing candidates sharing a parent's action name, yielding cleanly.
	var seen = {}
	for c in existing_cands:
		if parent_acts.has(str(c.get("action", ""))):
			seen[_content_key(c)] = true
			var pd = _cp()
			if pd:
				yield(pd, "completed")
			if abort or not _alive():
				abort = true
				return []

	var togs = []
	var dis = []
	var max_tog_exp = min(tog_specs.size(), max(max_variants * 2, 16))
	for si in range(max_tog_exp):
		if _deadline_hit():
			break
		var er = m.expand(seat, tog_specs[si])
		if typeof(er) == TYPE_DICTIONARY and er.has("candidate"):
			var cand = er.candidate
			var ck = _content_key(cand)
			if not seen.has(ck):
				seen[ck] = true
				togs.append(cand)
		var p = _cp()
		if p:
			yield(p, "completed")
		if abort or not _alive():
			abort = true
			return []

	if togs.size() < max_variants and not di_specs.empty() and not _deadline_hit():
		var max_di_exp = min(di_specs.size(), max((max_variants - togs.size()) * 2, 12))
		for si in range(max_di_exp):
			if _deadline_hit():
				break
			var er = m.expand(seat, di_specs[si])
			if typeof(er) == TYPE_DICTIONARY and er.has("candidate"):
				var cand = er.candidate
				var ck = _content_key(cand)
				if not seen.has(ck):
					seen[ck] = true
					dis.append(cand)
			var p = _cp()
			if p:
				yield(p, "completed")
			if abort or not _alive():
				abort = true
				return []

	var chosen_out = []
	if togs.size() > max_variants:
		var ctx = pol.begin(state, seat)
		var v_ord = []
		for i in range(togs.size()):
			v_ord.append([pol.score(ctx, togs[i]), i])
		v_ord.sort_custom(_ByScore, "lt")
		for i in range(max_variants):
			chosen_out.append(togs[v_ord[i][1]])
	else:
		chosen_out = togs
		var rem = max_variants - chosen_out.size()
		if rem > 0 and not dis.empty():
			if dis.size() > rem:
				var ctx = pol.begin(state, seat)
				var v_ord = []
				for i in range(dis.size()):
					v_ord.append([pol.score(ctx, dis[i]), i])
				v_ord.sort_custom(_ByScore, "lt")
				for i in range(rem):
					chosen_out.append(dis[v_ord[i][1]])
			else:
				for d in dis:
					chosen_out.append(d)

	us.expand += _now() - t0 - (host.paused_us - p0)
	return chosen_out


# Tick-sliced 1-ply preview (starts copy on a fresh slice and skips leaf legal_states(true)).
func _preview_sliced_co(m, id0, id1, us):
	if host.has_method("slice_elapsed_us") and host.slice_elapsed_us() > FRESH_COPY_SLICE_US:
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


func _solve_mat(payoff, us):
	var t0 = _now()
	var r = nash.solve_both(payoff, solve_iters, false)
	us.solve += _now() - t0
	return r


func _build_payoff_cands(sub_m_cands, sub_o_cands, seat, cache):
	var payoff = []
	for cm in sub_m_cands:
		var row = []
		var mid = int(cm.id)
		for co in sub_o_cands:
			var oid = int(co.id)
			var key = _pair_key(mid, oid) if seat == 0 else _pair_key(oid, mid)
			row.append(cache[key])
		payoff.append(row)
	return payoff


func _need_count(pairs, cache):
	var n = 0
	for pr in pairs:
		if not cache.has(_pair_key(pr[0], pr[1])):
			n += 1
	return n


func think_co(seat = 0):
	if not _alive():
		return {"aborted": true, "pick": null, "value": 0.0, "previews": 0, "tdi_previews": 0}
	sh.ctx_in()
	var m = sh.m
	abort = false
	var t_start = _now()
	var p_start = host.paused_us
	var fr_start = host.frames
	var us = {
		"policy": 0, "preview": 0, "value": 0, "solve": 0, "expand": 0,
		"copy": 0, "sim": 0, "open_br": 0, "legal": 0, "state": 0,
	}
	var counters = {"previews": 0, "tdi_previews": 0, "done": 0}
	var my_c = bases_of(m, seat)
	var op_c = bases_of(m, 1 - seat)
	var res = {
		"seat": seat, "aborted": false, "pick": null, "value": 0.0, "tdi_picked": false,
		"n_base": [my_c.size(), op_c.size()], "previews": 0, "tdi_previews": 0, "previews_done": 0,
		"sub_m": 0, "sub_o": 0, "us": us, "wall_ms": 0.0, "work_ms": 0.0, "frames": 0,
	}

	if my_c.size() <= 1:
		res.pick = my_c[0] if my_c.size() == 1 else null
		if _alive():
			res.value = vn.value(m._state(m.real), seat)
			sh.ctx_out()
		return res

	var state = m._state(m.real)
	var cache = {}

	# --- Single-player actionable turn (opponent has 1 move) ---
	if op_c.size() <= 1:
		var oid = int(op_c[0].id)
		var r_idx = _rank_co(state, seat, my_c, k_single, us, 1)
		if r_idx is GDScriptFunctionState:
			r_idx = yield(r_idx, "completed")
		if r_idx != null and not abort and _alive():
			var scored = []
			for idx in r_idx:
				if _deadline_hit():
					break
				var id0 = int(my_c[idx].id) if seat == 0 else oid
				var id1 = oid if seat == 0 else int(my_c[idx].id)
				var ev = _eval_pair_co(id0, id1, seat, cache, us, counters)
				if ev is GDScriptFunctionState:
					ev = yield(ev, "completed")
				if abort or not _alive():
					abort = true
					break
				scored.append([ev, idx])
			if not abort and scored.empty() and not r_idx.empty():
				res.pick = my_c[r_idx[0]]
				if _alive():
					res.value = vn.value(state, seat)
			elif not abort and not scored.empty():
				if temp > 0.0:
					var qs = []
					var best_q = scored[0][0]
					for s in scored:
						qs.append(s[0])
						if s[0] > best_q:
							best_q = s[0]
					res.pick = my_c[scored[_softmax_pick(qs, temp)][1]]
					res.value = best_q
				else:
					scored.sort_custom(_ByScore, "lt")
					var best_cand = my_c[scored[0][1]]
					var best_v = scored[0][0]
					if tdi_single_budget > 0 and not _should_stop_anytime(counters.previews):
						var parents = []
						for pi in range(min(3, scored.size())):
							parents.append(my_c[scored[pi][1]])
						var vars_c = _expand_variants_co(m, state, seat, parents, my_c, tdi_single_budget, us)
						if vars_c is GDScriptFunctionState:
							vars_c = yield(vars_c, "completed")
						if not abort and _alive() and vars_c != null:
							for vc in vars_c:
								if _should_stop_anytime(counters.previews):
									break
								var id0 = int(vc.id) if seat == 0 else oid
								var id1 = oid if seat == 0 else int(vc.id)
								var p_before = counters.previews
								var ev = _eval_pair_co(id0, id1, seat, cache, us, counters)
								if ev is GDScriptFunctionState:
									ev = yield(ev, "completed")
								counters.tdi_previews += counters.previews - p_before
								if abort or not _alive():
									abort = true
									break
								if ev > best_v + 1e-6:
									best_v = ev
									best_cand = vc
					res.pick = best_cand
					res.value = best_v
					res.tdi_picked = (best_cand.get("base") != null)
				res.sub_m = scored.size()
				res.sub_o = 1
		var t_end_1p = _now()
		res.aborted = abort
		res.previews = counters.previews
		res.tdi_previews = counters.tdi_previews
		res.previews_done = counters.done
		res.wall_ms = (t_end_1p - t_start) / 1000.0
		res.work_ms = (t_end_1p - t_start - (host.paused_us - p_start)) / 1000.0
		res.frames = host.frames - fr_start
		if _alive():
			sh.ctx_out()
		return res

	# --- Simultaneous turn: Sparse Double-Oracle + Support Toggle/DI Pass ---
	# SeedFix: rank whenever n > seed_k so small/hurt menus never poison the seed matrix.
	var my_pool = _rank_co(state, seat, my_c, pool_k, us, seed_k)
	if my_pool is GDScriptFunctionState:
		my_pool = yield(my_pool, "completed")
	var op_pool = null
	if not abort and _alive():
		op_pool = _rank_co(state, 1 - seat, op_c, pool_k, us, seed_k)
		if op_pool is GDScriptFunctionState:
			op_pool = yield(op_pool, "completed")

	if not abort and _alive() and my_pool != null and op_pool != null:
		var sk_m = min(seed_k, my_pool.size())
		var sk_o = min(seed_k, op_pool.size())
		var seed_m = []
		var seed_o = []
		for i in range(sk_m):
			seed_m.append(my_c[my_pool[i]])
		for j in range(sk_o):
			seed_o.append(op_c[op_pool[j]])

		# Evaluate seed matrix in concentric shells (1x1 -> 2x2 -> ... -> sk_m x sk_o)
		# so hitting hard_deadline_us on a slow PC always leaves a complete payoff submatrix.
		var cur_m = 0
		var cur_o = 0
		var max_shell = max(sk_m, sk_o)
		for sh_i in range(max_shell):
			if abort or not _alive() or _deadline_hit():
				break
			var next_m = min(sh_i + 1, sk_m)
			var next_o = min(sh_i + 1, sk_o)
			var shell_ok = true
			if next_m > cur_m:
				var cm_new = seed_m[next_m - 1]
				for j in range(next_o):
					if _deadline_hit():
						shell_ok = false
						break
					var co = seed_o[j]
					var id0 = int(cm_new.id) if seat == 0 else int(co.id)
					var id1 = int(co.id) if seat == 0 else int(cm_new.id)
					var ev = _eval_pair_co(id0, id1, seat, cache, us, counters)
					if ev is GDScriptFunctionState:
						ev = yield(ev, "completed")
					if abort or not _alive():
						abort = true
						shell_ok = false
						break
			if shell_ok and next_o > cur_o:
				var co_new = seed_o[next_o - 1]
				for i in range(cur_m):
					if _deadline_hit():
						shell_ok = false
						break
					var cm = seed_m[i]
					var id0 = int(cm.id) if seat == 0 else int(co_new.id)
					var id1 = int(co_new.id) if seat == 0 else int(cm.id)
					var ev = _eval_pair_co(id0, id1, seat, cache, us, counters)
					if ev is GDScriptFunctionState:
						ev = yield(ev, "completed")
					if abort or not _alive():
						abort = true
						shell_ok = false
						break
			if not shell_ok:
				break
			cur_m = next_m
			cur_o = next_o

		var sub_m_cands = []
		var sub_o_cands = []
		var in_m = {}
		var in_o = {}
		for i in range(cur_m):
			sub_m_cands.append(seed_m[i])
			in_m[int(seed_m[i].id)] = true
		for j in range(cur_o):
			sub_o_cands.append(seed_o[j])
			in_o[int(seed_o[j].id)] = true

		if not abort and _alive() and (sub_m_cands.empty() or sub_o_cands.empty()):
			res.pick = seed_m[0] if not seed_m.empty() else my_c[0]
			res.value = vn.value(state, seat)
		elif not abort and _alive():
			var payoff = _build_payoff_cands(sub_m_cands, sub_o_cands, seat, cache)
			var sol = _solve_mat(payoff, us)
			var row_p = sol[0]
			var col_p = sol[1]
			var val = sol[2]

			for _rnd in range(max_rounds):
				if abort or not _alive() or counters.previews >= max_previews or _should_stop_anytime(counters.previews):
					break
				var added = false
				var rem_m = []
				var rem_o = []
				for idx in my_pool:
					if not in_m.has(int(my_c[idx].id)):
						rem_m.append(my_c[idx])
				for idx in op_pool:
					if not in_o.has(int(op_c[idx].id)):
						rem_o.append(op_c[idx])
				if rem_m.empty() and rem_o.empty():
					break

				var op_sup = []
				for jp in range(col_p.size()):
					if col_p[jp] >= 0.03:
						op_sup.append(jp)
				if op_sup.empty():
					var bj = 0
					for jp in range(1, col_p.size()):
						if col_p[jp] > col_p[bj]:
							bj = jp
					op_sup.append(bj)

				var my_sup = []
				for ip in range(row_p.size()):
					if row_p[ip] >= 0.03:
						my_sup.append(ip)
				if my_sup.empty():
					var bi = 0
					for ip in range(1, row_p.size()):
						if row_p[ip] > row_p[bi]:
							bi = ip
					my_sup.append(bi)

				# Side M
				if not rem_m.empty() and counters.previews < max_previews and not _should_stop_anytime(counters.previews):
					var b_rem = max_previews - counters.previews
					var fill_res = max(0, sub_o_cands.size() - op_sup.size())
					var max_p = max(0, int((b_rem - fill_res) / max(1, op_sup.size())))
					var n_probe = min(max_p, rem_m.size())
					if n_probe > 0:
						var sup_sum = 0.0
						for jp in op_sup:
							sup_sum += col_p[jp]
						var best_c = null
						var best_ev = -1e9
						for pi in range(n_probe):
							if _should_stop_anytime(counters.previews):
								break
							var cand_m = rem_m[pi]
							var ev_sum = 0.0
							var ok_row = true
							for jp in op_sup:
								if _deadline_hit():
									ok_row = false
									break
								var co = sub_o_cands[jp]
								var id0 = int(cand_m.id) if seat == 0 else int(co.id)
								var id1 = int(co.id) if seat == 0 else int(cand_m.id)
								var vv = _eval_pair_co(id0, id1, seat, cache, us, counters)
								if vv is GDScriptFunctionState:
									vv = yield(vv, "completed")
								if abort or not _alive():
									abort = true
									ok_row = false
									break
								ev_sum += col_p[jp] * vv
							if not ok_row or abort:
								break
							var ev_avg = ev_sum / sup_sum
							if ev_avg > best_ev:
								best_ev = ev_avg
								best_c = cand_m
						if not abort and _alive() and best_c != null and best_ev > val + 0.005 and not _deadline_hit():
							var fill_prs = []
							for co in sub_o_cands:
								fill_prs.append([int(best_c.id), int(co.id)] if seat == 0 else [int(co.id), int(best_c.id)])
							var need = _need_count(fill_prs, cache)
							if counters.previews + need <= max_previews + 2:
								var fill_ok_m = true
								for pr in fill_prs:
									if _deadline_hit():
										fill_ok_m = false
										break
									var fv = _eval_pair_co(pr[0], pr[1], seat, cache, us, counters)
									if fv is GDScriptFunctionState:
										fv = yield(fv, "completed")
									if abort or not _alive():
										abort = true
										fill_ok_m = false
										break
								if fill_ok_m and not abort:
									sub_m_cands.append(best_c)
									in_m[int(best_c.id)] = true
									added = true

				# Side O
				if not abort and _alive() and not rem_o.empty() and counters.previews < max_previews and not _should_stop_anytime(counters.previews):
					var b_rem = max_previews - counters.previews
					var fill_res = max(0, sub_m_cands.size() - my_sup.size())
					var max_p = max(0, int((b_rem - fill_res) / max(1, my_sup.size())))
					var n_probe = min(max_p, rem_o.size())
					if n_probe > 0:
						var sup_sum = 0.0
						for ip in my_sup:
							sup_sum += row_p[ip]
						var best_c = null
						var best_ev = 1e9
						for pj in range(n_probe):
							if _should_stop_anytime(counters.previews):
								break
							var cand_o = rem_o[pj]
							var ev_sum = 0.0
							var ok_col = true
							for ip in my_sup:
								if _deadline_hit():
									ok_col = false
									break
								var cm = sub_m_cands[ip]
								var id0 = int(cm.id) if seat == 0 else int(cand_o.id)
								var id1 = int(cand_o.id) if seat == 0 else int(cm.id)
								var vv = _eval_pair_co(id0, id1, seat, cache, us, counters)
								if vv is GDScriptFunctionState:
									vv = yield(vv, "completed")
								if abort or not _alive():
									abort = true
									ok_col = false
									break
								ev_sum += row_p[ip] * vv
							if not ok_col or abort:
								break
							var ev_avg = ev_sum / sup_sum
							if ev_avg < best_ev:
								best_ev = ev_avg
								best_c = cand_o
						if not abort and _alive() and best_c != null and best_ev < val - 0.005 and not _deadline_hit():
							var fill_prs = []
							for cm in sub_m_cands:
								fill_prs.append([int(cm.id), int(best_c.id)] if seat == 0 else [int(best_c.id), int(cm.id)])
							var need = _need_count(fill_prs, cache)
							if counters.previews + need <= max_previews + 2:
								var fill_ok_o = true
								for pr in fill_prs:
									if _deadline_hit():
										fill_ok_o = false
										break
									var fv = _eval_pair_co(pr[0], pr[1], seat, cache, us, counters)
									if fv is GDScriptFunctionState:
										fv = yield(fv, "completed")
									if abort or not _alive():
										abort = true
										fill_ok_o = false
										break
								if fill_ok_o and not abort:
									sub_o_cands.append(best_c)
									in_o[int(best_c.id)] = true
									added = true

				if not added or abort or not _alive():
					break
				payoff = _build_payoff_cands(sub_m_cands, sub_o_cands, seat, cache)
				sol = _solve_mat(payoff, us)
				row_p = sol[0]
				col_p = sol[1]
				val = sol[2]

			# --- Post-Search Support Toggle / DI Pass (Intermediate tier only; skipped if temp > 0) ---
			if not abort and _alive() and temp <= 0.0 and tdi_budget > 0 and not _deadline_hit():
				var op_sup2 = []
				for jp in range(col_p.size()):
					if col_p[jp] >= 0.05:
						op_sup2.append(jp)
				if op_sup2.empty():
					var bj2 = 0
					for jp in range(1, col_p.size()):
						if col_p[jp] > col_p[bj2]:
							bj2 = jp
					op_sup2.append(bj2)

				var sup_ord = []
				for i in range(sub_m_cands.size()):
					sup_ord.append([row_p[i], i])
				sup_ord.sort_custom(_ByScore, "lt")
				var parents = []
				for si in range(min(3, sup_ord.size())):
					if sup_ord[si][0] >= 0.05:
						parents.append(sub_m_cands[sup_ord[si][1]])
				if parents.empty():
					parents.append(sub_m_cands[sup_ord[0][1]])

				var fill_cost = max(0, sub_o_cands.size() - op_sup2.size())
				var max_vars = max(0, int((tdi_budget - fill_cost) / max(1, op_sup2.size())))
				if max_vars > 0:
					var existing_all = sub_m_cands + my_c
					var vars_c = _expand_variants_co(m, state, seat, parents, existing_all, min(max_vars, 10), us)
					if vars_c is GDScriptFunctionState:
						vars_c = yield(vars_c, "completed")
					if not abort and _alive() and vars_c != null and not vars_c.empty():
						var sup_sum2 = 0.0
						for jp in op_sup2:
							sup_sum2 += col_p[jp]
						var scored_v = []
						for vc in vars_c:
							if _deadline_hit():
								break
							var ev_s = 0.0
							var ok_v = true
							for jp in op_sup2:
								if _deadline_hit():
									ok_v = false
									break
								var co = sub_o_cands[jp]
								var id0 = int(vc.id) if seat == 0 else int(co.id)
								var id1 = int(co.id) if seat == 0 else int(vc.id)
								var p_before = counters.previews
								var vv = _eval_pair_co(id0, id1, seat, cache, us, counters)
								if vv is GDScriptFunctionState:
									vv = yield(vv, "completed")
								counters.tdi_previews += counters.previews - p_before
								if abort or not _alive():
									abort = true
									ok_v = false
									break
								ev_s += col_p[jp] * vv
							if not ok_v or abort:
								break
							var ev_a = ev_s / sup_sum2
							if ev_a > val + 0.004:
								scored_v.append([ev_a, int(vc.id), vc])
						if not abort and _alive() and not scored_v.empty():
							scored_v.sort_custom(_ByScore, "lt")
							var added_tdi = false
							for vi in range(min(2, scored_v.size())):
								if _deadline_hit():
									break
								var vc = scored_v[vi][2]
								var fill_prs = []
								for co in sub_o_cands:
									fill_prs.append([int(vc.id), int(co.id)] if seat == 0 else [int(co.id), int(vc.id)])
								var need = _need_count(fill_prs, cache)
								if counters.tdi_previews + need <= tdi_budget + 4:
									var fill_ok_t = true
									for pr in fill_prs:
										if _deadline_hit():
											fill_ok_t = false
											break
										var p_before = counters.previews
										var fv = _eval_pair_co(pr[0], pr[1], seat, cache, us, counters)
										if fv is GDScriptFunctionState:
											fv = yield(fv, "completed")
										counters.tdi_previews += counters.previews - p_before
										if abort or not _alive():
											abort = true
											fill_ok_t = false
											break
									if fill_ok_t and not abort:
										sub_m_cands.append(vc)
										in_m[int(vc.id)] = true
										added_tdi = true
							if added_tdi and not abort and _alive():
								payoff = _build_payoff_cands(sub_m_cands, sub_o_cands, seat, cache)
								sol = _solve_mat(payoff, us)
								row_p = sol[0]
								col_p = sol[1]
								val = sol[2]

			if not abort and _alive():
				res.value = val
				if temp > 0.0:
					var op_sup_t = []
					for jp in range(col_p.size()):
						if col_p[jp] >= 0.03:
							op_sup_t.append(jp)
					if op_sup_t.empty():
						var bjt = 0
						for jp in range(1, col_p.size()):
							if col_p[jp] > col_p[bjt]:
								bjt = jp
						op_sup_t.append(bjt)
					var sst = 0.0
					for jp in op_sup_t:
						sst += col_p[jp]
					var cands_t = []
					var qs_t = []
					var seen_t = {}
					var all_try = sub_m_cands.duplicate()
					for idx in my_pool:
						all_try.append(my_c[idx])
					for cm in all_try:
						var cid = int(cm.id)
						if seen_t.has(cid):
							continue
						var have_all = true
						var ev_t = 0.0
						for jp in op_sup_t:
							var co = sub_o_cands[jp]
							var key = _pair_key(cid, int(co.id)) if seat == 0 else _pair_key(int(co.id), cid)
							if not cache.has(key):
								have_all = false
								break
							ev_t += col_p[jp] * cache[key]
						if have_all:
							seen_t[cid] = true
							cands_t.append(cm)
							qs_t.append(ev_t / sst)
					res.pick = cands_t[_softmax_pick(qs_t, temp)]
				else:
					var actions = []
					for cm in sub_m_cands:
						actions.append(str(cm.get("action", "")))
					var probs = floor_mixed_strategy(row_p, actions) if floor_mixed else row_p
					var pi = _sample(probs)
					res.pick = sub_m_cands[pi]
					res.tdi_picked = (res.pick.get("base") != null)
				res.sub_m = sub_m_cands.size()
				res.sub_o = sub_o_cands.size()

	var t_end = _now()
	res.aborted = abort
	res.previews = counters.previews
	res.tdi_previews = counters.tdi_previews
	res.previews_done = counters.done
	res.wall_ms = (t_end - t_start) / 1000.0
	res.work_ms = (t_end - t_start - (host.paused_us - p_start)) / 1000.0
	res.frames = host.frames - fr_start
	if _alive():
		sh.ctx_out()
	return res
