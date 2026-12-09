extends Reference
# Candidates.generate() (the mod's Candidates.gd, the generator set 6 / 7 seats use), step for step on the
# generator's own state and helpers, with slice checks between moves, between candidate builds and between the
# set-5 / set-7 metadata passes, so a turn's opening never blocks a frame for a whole seat's generation.
# SYNC: a copy of Candidates.gd generate() (public mod, Nov 27 build, plus mod/candidates-speed e038f7d's end_batch and
# xy_kids reset); re-copy if that changes. The parity run checks
# it against generate() itself on every restored decision (AnytimeTap.gd, WSBOT_COGEN_CHECK).
#
#   var cs = CoGen.new().generate_co(gen, host, shadow)   # GDScriptFunctionState while running

var no_yield = false  # debug: never pause (one block, as generate() runs)
var yield_at = {"moves": true, "builds": true, "meta": true}  # which loops may pause


func _alive(g, host, ctx):
	if host.get("abort_requested") == true:
		return false
	return is_instance_valid(g) and is_instance_valid(g.fighter) and is_instance_valid(ctx) and is_instance_valid(ctx.m)


func _cp(host, ctx, where = "moves"):
	if not no_yield and yield_at.get(where, true) and host.over():
		return host.pause(ctx)
	return null


func generate_co(g, host, ctx):
	if g.has_method("end_batch"):  # mod/candidates-speed: a batch never outlives its decision
		g.end_batch()
	g._new_epoch()
	g._activate_extra()
	g.recipes = {}
	g.extra_cache = {}
	g.factor_cache = {}
	g.di_values = g._di_values()
	g.extra_sets = {}
	g.panel_slots = {}
	g.pool_slots = {}
	g.switch_slots = {}
	g.aimed_cache = {}
	if g.get("xy_kids") != null:  # mod/candidates-speed: this decision's cached xy children start empty
		g.xy_kids = {}
	g.turn_sections = null
	g._new_d5()
	var cont_sets = g._sets_for(null)
	var moves = []
	var cont = [g._recipe(null, {}, 0, null)]
	if g.fighter.di_enabled and g.fighter.current_state().is_hurt_state:
		for d in g.HURT_CONTINUE_BASE_DI:
			var r = g._recipe(null, {}, 0, null)
			r.di = int(d)
			cont.append(r)
	for k in range(1, cont_sets.size()):
		cont.append(g._recipe(null, {}, k, null))
	moves.append({"state": null, "recipes": cont})
	var listed = {}
	for state in g.legal_states():
		moves.append({"state": state, "recipes": g._data_recipes(state, 0)})
		listed[state.name] = true
		var p = _cp(host, ctx)
		if p:
			yield(p, "completed")
			if not _alive(g, host, ctx):
				return []
	for k in range(1, cont_sets.size()):
		if not g._changes_input(cont_sets[k]):
			continue
		g._activate_extra()
		var err = g._apply_set(cont_sets[k], null)
		var legal_k = g.legal_states() if err == "" else []
		g._activate_extra()
		for state in legal_k:
			if listed.has(state.name):
				continue
			var j = g._find_set(g._sets_for(state), cont_sets[k])
			if j > 0 and g._validate_recipe(g._recipe(state, {}, j, null)) == "":
				moves.append({"state": state, "recipes": g._data_recipes(state, j)})
				listed[state.name] = true
				var p = _cp(host, ctx)
				if p:
					yield(p, "completed")
					if not _alive(g, host, ctx):
						return []
	if g.set7.get("multi_xy_base", false):
		for m in moves:
			if m.state != null:
				g._same_value_entries(m.state, m.recipes)
	if g._s5("draw_base"):
		for m in moves:
			if m.state != null and not m.recipes.empty():
				var r = g._draw_entry(m.recipes[0])
				if r != null:
					m.recipes.append(r)
	var keep = g._budget(moves)
	var out = []
	for i in range(moves.size()):
		for v in range(moves[i].recipes.size()):
			if keep[i][v]:
				var r = moves[i].recipes[v]
				var c = g._build(r)
				c["id"] = out.size()
				g.recipes[c.id] = r
				out.append(c)
				var p = _cp(host, ctx, "builds")
				if p:
					yield(p, "completed")
					if not _alive(g, host, ctx):
						return []
	if g.d5.applies:
		if g._s5("gun_aim_fine"):
			g._set_fans(out)
		for c in out:
			g._set5_meta(c, g.recipes[c.id])
	if g.set7.get("xy_fine", false) or g.set7.get("di_fine_all", false):
		for c in out:
			g._set7_meta(c, g.recipes[c.id])
			var p = _cp(host, ctx, "meta")
			if p:
				yield(p, "completed")
				if not _alive(g, host, ctx):
					return []
	if g.set7.get("multi_xy", false):
		for c in out:
			g._l3_meta(c, g.recipes[c.id])
	for c in out:
		g.d5.keys.append(g._cand_key(c))
	return out
