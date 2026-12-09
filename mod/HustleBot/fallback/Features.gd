extends Reference
# State features version 3 (yomibench features.encode): a protocol state, from one seat's point of view, as 355
# numbers and 22 vocabulary ids. Egocentric and mirrored: "me" is the seat evaluated and x is flipped so the
# opponent is on the positive side (positions, velocities, facing, aims, DI, hitbox directions, MIRRORED_RAW).
# Numbers are raw (the networks fold their standardization into their weights); names map to the model's frozen
# vocabulary ids (0 = unseen). `raw` holds only values that changed since the match start; an absent one is the
# character's start value from the model's `raw_defaults`. Any port must compute these exactly the same way.
#
# vocab: {"ids": {category: {name: id}}, "raw_defaults": {character: {field: value}}} (a weights file's "vocab").

const OBJECT_SLOTS = 8
const PLAYER_NUMS = 17
const TIMING_NUMS = 4
const MOVE_NUMS = 21
const SHARED_RAW = ["penalty", "sadness_immunity_ticks", "air_movements_left", "combo_proration",
	"hitstun_decay_combo_count", "grounded_hits_taken", "wall_slams", "combo_damage", "blockstun_ticks",
	"wakeup_throw_immunity_ticks", "initiative", "invulnerable", "projectile_invulnerable", "throw_invulnerable",
	"touching_wall", "in_blockstring", "feinting", "used_air_dodge", "counterhit_this_turn", "state_interruptable",
	"state_hit_cancellable", "super_meter_used_recently", "parried", "got_parried"]
const CHARACTERS = ["Ninja", "Cowboy", "Robot", "Wizard", "Mutant"]
const CHARACTER_RAW = {
	"Ninja": ["momentum_stores", "stored_momentum_x", "stored_momentum_y", "stored_speed_1", "stored_speed_2",
		"stored_speed_3", "current_momentum", "sticky_bombs_left", "can_summon_kunai", "can_summon_kick",
		"bomb_thrown", "whip_beam_charged", "skull_shaker_bleed_ticks", "can_divekick_hop",
		"used_grappling_hook", "quick_slash_move_dir_x", "quick_slash_start_pos_x"],
	"Cowboy": ["bullets_left", "has_gun", "consecutive_shots", "active_time_bullets", "shifting", "drift_effect",
		"lightning_slice_x", "shot_dir_x", "shot_dir_y", "stance_teleport_x", "stance_teleport_y",
		"fatal_cut_move_dir_x", "fatal_cut_move_dir_y", "fatal_cut_start_pos_x", "fatal_cut_start_pos_y"],
	"Robot": ["armor_pips", "armor_active", "fly_ticks_left", "loic_meter", "can_loic", "kill_process_super_level",
		"magnet_ticks_left", "magnet_installed", "can_ground_pound", "orbital_strike_out", "loic_dir"],
	"Wizard": ["hover_left", "hovering", "fast_falling", "geyser_charge", "orb_duration", "gusts_in_combo",
		"flame_wave_cooldown", "can_flame_wave", "can_vile_clutch"],
	"Mutant": ["install_ticks", "juke_pips", "juke_ticks", "air_vaults", "bc_charge", "can_air_dash",
		"juke_dir_x", "juke_dir_y"],
}
# Raw values in world x: flipped with the view (lightning_slice_x is facing-relative, so it is not).
const MIRRORED_RAW = {"stored_momentum_x": true, "quick_slash_move_dir_x": true, "quick_slash_start_pos_x": true,
	"shot_dir_x": true, "stance_teleport_x": true, "fatal_cut_move_dir_x": true, "fatal_cut_start_pos_x": true,
	"loic_dir": true, "juke_dir_x": true}
const OBJECT_NUMS = 11
const N_NUMERIC = 355
const N_CATEGORICAL = 22

const FAR = 1000.0
const NEAR = 80.0
const SOON = 120.0
const NO_HIT_YET = 60.0

var py = null


func _init(py_ = null):
	py = py_ if py_ != null else load(get_script().resource_path.get_base_dir() + "/PyCompat.gd").new()


func vocab_id(vocab, cat, name):
	var table = vocab.ids.get(cat)
	if table == null:
		return 0
	return table.get(name, 0)


# 1 when `seat` stands left of (or level with) the opponent, else -1 (policy.view_flip).
func view_flip(state, seat):
	return 1.0 if state.players[seat].x <= state.players[1 - seat].x else -1.0


# (aim x, aim y, amount, parry timing, parry height) from a move's submitted data (features._move_data).
func move_data(data):
	var out = {"aim": null, "amount": 0.0, "timing": 0.0, "height": 0.0}
	_walk_data(data, "", out)
	var aim = out.aim if out.aim != null else [0.0, 0.0]
	return [aim[0], aim[1], out.amount, out.timing, out.height]


func _walk_data(d, key, out):
	if typeof(d) != TYPE_DICTIONARY:
		return
	if key == "Block Height":
		out.height = py.num(d.get("y"))
	elif d.has("x") and d.has("y"):
		if out.aim == null:
			out.aim = [py.num(d.x), py.num(d.y)]
	elif d.has("x"):
		out.amount = py.num(d.x)
	elif d.has("count"):
		out.timing = py.num(d["count"])
	else:
		for k in d:
			_walk_data(d[k], k, out)


# The hardest-hitting hitbox of `hbs` (first on ties), or null.
func main_hitbox(hbs):
	var best = null
	var bd = 0.0
	for h in hbs:
		var dmg = py.num(h.get("damage"))
		if best == null or dmg > bd:
			best = h
			bd = dmg
	return best


func _move(p, flip, nums):
	if not p.has("hitboxes"):  # a pre-v3 state: no move fields (`di` may have been filled in)
		var di0 = p.get("di")
		if not py.truthy(di0):
			di0 = {}
		for _k in range(7):
			nums.append(0.0)
		nums.append(py.num(di0.get("x")) * flip)
		nums.append(py.num(di0.get("y")))
		for _k in range(MOVE_NUMS - 9):
			nums.append(0.0)
		return
	var md = move_data(p.get("state_data"))
	var ax = md[0]
	var ay = md[1]
	var aim_len = py.hypot(ax, ay)
	if aim_len != 0.0:
		ax = ax / aim_len
		ay = ay / aim_len
	var di = p.get("di")
	if not py.truthy(di):
		di = {}
	var used = p.get("combo_moves_used")
	if not py.truthy(used):
		used = {}
	var used_sum = 0.0
	var used_max = 0.0
	var first = true
	for k in used:
		var v = py.num(used[k])
		used_sum += v
		if first or v > used_max:
			used_max = v
		first = false
	var this_uses = 0.0
	var st_name = py.py_str(p.get("state", ""))
	if used.has(st_name):
		this_uses = py.num(used[st_name])
	var tick = py.num(p.get("state_tick"))
	var pending = []
	var any_active = false
	var hit_in = NO_HIT_YET  # min over the pending hitboxes, NO_HIT_YET when there are none
	for h in p.hitboxes:
		if py.truthy(h.get("active")) or tick < py.num(h.get("start_tick")) + py.num(h.get("active_ticks")):
			var dt = max(0.0, py.num(h.get("start_tick")) - tick)
			if pending.empty() or dt < hit_in:
				hit_in = dt
			pending.append(h)
			if py.truthy(h.get("active")):
				any_active = true
	var main = main_hitbox(pending)
	# A fighter's hitboxes point the way the fighter faces (a hitbox's own facing is only kept up to date
	# while it is active).
	var facing = py.num(p.get("facing", 1))
	if facing == 0.0:
		facing = 1.0
	nums.append(1.0)
	nums.append(ax * flip)
	nums.append(ay)
	nums.append(aim_len)
	nums.append(md[2])
	nums.append(md[3])
	nums.append(md[4])
	nums.append(py.num(di.get("x")) * flip)
	nums.append(py.num(di.get("y")))
	nums.append(used_sum)
	nums.append(float(used.size()))
	nums.append(used_max)
	nums.append(this_uses)
	nums.append(float(pending.size()))
	nums.append(1.0 if any_active else 0.0)
	nums.append(hit_in)
	if main != null:
		nums.append(py.num(main.get("damage")))
		nums.append(py.num(main.get("dir_x")) * facing * flip)
		nums.append(py.num(main.get("dir_y")))
		nums.append(py.num(main.get("knockback")))
		nums.append(py.num(main.get("hit_height")))
	else:
		for _k in range(5):
			nums.append(0.0)


func _player(p, flip, vocab, nums, cats):
	var ch = py.py_str(p.get("character", ""))
	var raw = p.get("raw", {})
	var defaults = vocab.raw_defaults.get(ch, {})
	var length = p.get("state_length")
	length = float(length) if py.truthy(length) else 0.0
	var st_tick = float(p.get("state_tick", 0))
	nums.append(float(p.hp) / float(p.max_hp))
	nums.append(float(p.x) * flip)
	nums.append(float(p.get("y", 0.0)))
	nums.append(float(p.get("vx", 0.0)) * flip)
	nums.append(float(p.get("vy", 0.0)))
	nums.append(float(p.get("facing", 1)) * flip)
	nums.append(st_tick)
	nums.append(float(p.get("hitlag", 0)))
	nums.append(1.0 if py.truthy(p.get("busy_interrupt", false)) else 0.0)
	nums.append(1.0 if py.truthy(p.get("grounded", true)) else 0.0)
	nums.append(float(p.get("meter", 0)))
	nums.append(float(p.get("meter_partial", 0)))
	nums.append(float(p.get("burst", 0)))
	nums.append(float(p.get("burst_partial", 0)))
	nums.append(float(p.get("combo", 0)))
	nums.append(float(p.get("air_options", 0)))
	nums.append(float(p.get("feints", 0)))
	nums.append(length)
	nums.append(max(0.0, length - st_tick))
	nums.append(py.num(p.get("state_iasa")))
	nums.append(py.num(p.get("hitstun")))
	_move(p, flip, nums)
	for name in SHARED_RAW:
		nums.append(_rv(raw, defaults, name, flip))
	for c in CHARACTERS:
		var names = CHARACTER_RAW[c]
		if c == ch:
			for name in names:
				nums.append(_rv(raw, defaults, name, flip))
		else:
			for _k in range(names.size()):
				nums.append(0.0)
	cats.append(vocab_id(vocab, "state", py.py_str(p.get("state", ""))))
	cats.append(vocab_id(vocab, "stance", py.py_str(p.get("stance", ""))))
	cats.append(vocab_id(vocab, "char", ch))


func _rv(raw, defaults, name, flip):
	var v = py.num(raw[name] if raw.has(name) else defaults.get(name, 0))
	return v * flip if MIRRORED_RAW.has(name) else v


# (active, damage, dir x, dir y) of an object's hardest-hitting active hitbox.
func object_hit(o, flip):
	var act = []
	for h in o.get("hitboxes", []):
		if py.truthy(h.get("active")):
			act.append(h)
	var main = main_hitbox(act)
	if main == null:
		return [0.0, 0.0, 0.0, 0.0]
	var facing = py.num(main.get("facing", 1))
	if facing == 0.0:
		facing = 1.0
	return [1.0, py.num(main.get("damage")), py.num(main.get("dir_x")) * facing * flip, py.num(main.get("dir_y"))]


func _threats(objs, hits, target, nums):
	var tx = float(target.x)
	var ty = float(target.get("y", 0.0))
	var active = 0.0
	var damage = 0.0
	var near = 0.0
	var nearest = FAR
	var soonest = SOON
	for k in range(objs.size()):
		var o = objs[k]
		var hit = hits[k]
		if hit[0] == 0.0:
			continue
		var rx = tx - float(o.x)
		var ry = ty - float(o.y)
		var dist = py.hypot(rx, ry)
		active += 1.0
		damage += hit[1]
		nearest = min(nearest, dist)
		if dist < NEAR:
			near += hit[1]
		var closing = (rx * float(o.get("vx", 0.0)) + ry * float(o.get("vy", 0.0))) / dist if dist != 0.0 else 0.0
		if closing > 0.0:
			soonest = min(soonest, dist / closing)
	nums.append(float(objs.size()))
	nums.append(active)
	nums.append(damage)
	nums.append(nearest)
	nums.append(near)
	nums.append(soonest)


# features.encode's object order: nearest to either fighter (Manhattan) first, stable.
func sorted_objects(state, me, opp):
	var objects = state.get("objects", [])
	var mx = float(me.x)
	var my = float(me.get("y", 0.0))
	var ox = float(opp.x)
	var oy = float(opp.get("y", 0.0))
	var keys = []
	for o in objects:
		var x = float(o.x)
		var y = float(o.y)
		keys.append(min(abs(x - mx) + abs(y - my), abs(x - ox) + abs(y - oy)))
	var out = []
	for i in py.stable_order(keys):
		out.append(objects[i])
	return out


func is_mine(o, my_id):
	return py.eq_num(o.get("owner"), my_id)


# [numbers (Array of floats, N_NUMERIC), ids (Array of ints, N_CATEGORICAL)] for `seat`.
func encode(state, seat, vocab):
	var me = state.players[seat]
	var opp = state.players[1 - seat]
	var flip = 1.0 if me.x <= opp.x else -1.0
	var nums = []
	var cats = []
	_player(me, flip, vocab, nums, cats)
	_player(opp, flip, vocab, nums, cats)
	var my_id = seat + 1  # objects' owner is the player id
	var mx = float(me.x)
	var my = float(me.get("y", 0.0))
	var ox = float(opp.x)
	var oy = float(opp.get("y", 0.0))
	var objs = sorted_objects(state, me, opp)
	var hits = []
	for o in objs:
		hits.append(object_hit(o, flip))
	for k in range(OBJECT_SLOTS):
		if k < objs.size():
			var o = objs[k]
			var hk = hits[k]
			nums.append(1.0)
			nums.append(1.0 if is_mine(o, my_id) else 0.0)
			nums.append((float(o.x) - mx) * flip)
			nums.append(float(o.y) - my)
			nums.append(float(o.get("vx", 0.0)) * flip)
			nums.append(float(o.get("vy", 0.0)))
			nums.append(float(o.get("state_tick", 0)))
			nums.append(hk[0])
			nums.append(hk[1])
			nums.append(hk[2])
			nums.append(hk[3])
			cats.append(vocab_id(vocab, "kind", py.py_str(o.get("kind", o.get("name", "")))))
			cats.append(vocab_id(vocab, "ostate", py.py_str(o.get("state", ""))))
		else:
			for _k in range(OBJECT_NUMS):
				nums.append(0.0)
			cats.append(0)
			cats.append(0)
	# Time left rather than the tick, so a different game length doesn't shift the input.
	var time_left = state.get("time_left", 3600 - state.get("tick", 0))
	nums.append(float(time_left))
	nums.append((ox - mx) * flip)
	nums.append(oy - my)
	var mine_o = []
	var mine_h = []
	var theirs_o = []
	var theirs_h = []
	for k in range(objs.size()):
		if is_mine(objs[k], my_id):
			mine_o.append(objs[k])
			mine_h.append(hits[k])
		else:
			theirs_o.append(objs[k])
			theirs_h.append(hits[k])
	_threats(mine_o, mine_h, opp, nums)
	_threats(theirs_o, theirs_h, me, nums)
	return [nums, cats]
