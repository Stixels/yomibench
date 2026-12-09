extends Reference
# The Python behaviour the networks' inputs were defined with (yomibench features.py, policy_v2.py), for
# GDScript values as the mod builds them: truthiness, float(), str(), type names, json.dumps, zlib.crc32.
# Wherever a string is hashed or looked up it must equal Python's byte for byte, so these follow CPython:
# True/False/None, repr() of floats (shortest round trip), json.dumps escapes and separators.
# Types: the networks were trained on the mod's values as JSON.print sends them (the training data keeps that):
# a float with an integral value prints without a decimal point and arrives in Python as an int. So where a type
# shows in a string (str, json.dumps, type names), an integral float below 9e15 counts as an int (`py_value`).

var _crc_table = []
var _bucket_cache = {}


func _init():
	for n in range(256):
		var c = n
		for _k in range(8):
			if c & 1:
				c = 0xEDB88320 ^ (c >> 1)
			else:
				c = c >> 1
		_crc_table.append(c)


# zlib.crc32 of the string's UTF-8 bytes.
func crc32(s):
	var c = 0xFFFFFFFF
	for b in s.to_utf8():
		c = _crc_table[(c ^ b) & 0xFF] ^ (c >> 8)
	return c ^ 0xFFFFFFFF


# zlib.crc32(key.encode()) % n, cached (as policy_v2._bucket).
func bucket(key, n):
	var k = str(n) + ":" + key
	if _bucket_cache.has(k):
		return _bucket_cache[k]
	var b = crc32(key) % n
	_bucket_cache[k] = b
	return b


# Python truthiness.
func truthy(v):
	v = py_value(v)
	match typeof(v):
		TYPE_NIL:
			return false
		TYPE_BOOL:
			return v
		TYPE_INT, TYPE_REAL:
			return v != 0
		TYPE_STRING:
			return v != ""
		TYPE_ARRAY, TYPE_DICTIONARY, TYPE_RAW_ARRAY, TYPE_INT_ARRAY, TYPE_REAL_ARRAY, TYPE_STRING_ARRAY:
			return not v.empty()
	return true


func is_number(v):
	return typeof(v) == TYPE_INT or typeof(v) == TYPE_REAL


func is_none(v):  # a null Object is "[Object:null]" in Python (py_value), not None
	return typeof(v) == TYPE_NIL


# features._num: bools and numbers as floats, numeric strings (fixed-point values) parsed, anything else 0.
func num(v):
	match typeof(v):
		TYPE_BOOL:
			return 1.0 if v else 0.0
		TYPE_INT, TYPE_REAL:
			return float(v)
		TYPE_STRING:
			return str_float(v)
	return 0.0


# Python float(s) for a string, 0.0 where Python raises: correctly rounded (the game's String.to_float is single
# precision). Fixed-point strings (a handful of digits) take the exact fast path: digits < 2^53 times or over
# an exact power of ten <= 1e22 is one correctly rounded operation; anything longer is settled on exact decimals.
var _float_cache = {}
var _pow10 = []


func str_float(s):
	if _float_cache.has(s):
		return _float_cache[s]
	var v = _parse_float(s)
	if _float_cache.size() < 100000:
		_float_cache[s] = v
	return v


func _parse_float(s):
	var t = s.strip_edges()
	var l = t.to_lower()
	var neg = l.begins_with("-")
	var body = l.substr(1) if (l.begins_with("-") or l.begins_with("+")) else l
	if body == "inf" or body == "infinity":
		return -INF if neg else INF
	if body == "nan":
		return NAN
	var digits = ""   # significant digits, leading zeros dropped
	var q = 0         # value = int(digits) * 10^q
	var seen_digit = false
	var seen_dot = false
	var i = 0
	var n = body.length()
	var prev_digit = false
	while i < n:
		var c = body.ord_at(i)
		if c >= 48 and c <= 57:
			seen_digit = true
			prev_digit = true
			if not (digits == "" and c == 48):
				digits += char(c)
			if seen_dot:
				q -= 1
		elif c == 95 and prev_digit and i + 1 < n and body.ord_at(i + 1) >= 48 and body.ord_at(i + 1) <= 57:
			prev_digit = false  # PEP 515 underscore between digits
		elif c == 46 and not seen_dot:
			seen_dot = true
			prev_digit = false
		else:
			break
		i += 1
	if not seen_digit:
		return 0.0
	if i < n:  # exponent
		if body.ord_at(i) != 101:
			return 0.0
		i += 1
		var es = 1
		if i < n and (body.ord_at(i) == 43 or body.ord_at(i) == 45):
			es = -1 if body.ord_at(i) == 45 else 1
			i += 1
		var ev = 0
		var any = false
		while i < n:
			var c = body.ord_at(i)
			if c >= 48 and c <= 57:
				ev = min(ev * 10 + (c - 48), 100000)
				any = true
			elif not (c == 95 and any and i + 1 < n and body.ord_at(i + 1) >= 48 and body.ord_at(i + 1) <= 57):
				return 0.0
			i += 1
		if not any:
			return 0.0
		q += es * ev
	var zero = 0.0
	if digits == "":
		return -zero if neg else zero
	# trailing zeros into the exponent
	while digits.length() > 1 and digits.ends_with("0"):
		digits = digits.substr(0, digits.length() - 1)
		q += 1
	if _pow10.empty():
		var p = 1.0
		for _k in range(23):
			_pow10.append(p)
			p *= 10.0
	var v = 0.0
	if digits.length() <= 15 and q >= -22 and q <= 22:
		var m = float(int(digits))
		v = m * _pow10[q] if q >= 0 else m / _pow10[-q]
	else:
		v = _slow_float(digits, q)
	return -v if neg else v


func _bits_of(x):
	var buf = StreamPeerBuffer.new()
	buf.put_double(x)
	var by = buf.data_array
	var bits = 0
	for i in range(8):
		bits |= by[i] << (8 * i)
	return bits


func _of_bits(bits):
	var buf = StreamPeerBuffer.new()
	buf.put_64(bits)
	buf.seek(0)
	return buf.get_double()


# [lo, x, hi, q, even]: the rounding interval of a positive finite double as decimal big integers N * 10^q
# (4x resolution); strtod gives this double for a decimal strictly inside, and on an end when `even`.
func _interval(x):
	var bits = _bits_of(x)
	var eb = (bits >> 52) & 0x7FF
	var frac = bits & 0xFFFFFFFFFFFFF
	var mant = frac
	var e2 = -1074
	if eb != 0:
		mant = frac | (1 << 52)
		e2 = eb - 1075
	var lo_gap = 1 if (frac == 0 and eb > 1) else 2  # the next double down is half as far at a power of two
	var big = [_big(4 * mant - lo_gap), _big(4 * mant), _big(4 * mant + 2)]
	var k = e2 - 2
	var q = 0
	if k >= 0:
		for j in range(3):
			_big_mul_pow(big[j], 2, k)
	else:
		for j in range(3):
			_big_mul_pow(big[j], 5, -k)
		q = k
	return [big[0], big[1], big[2], q, mant % 2 == 0]


# compare a * 10^qa with b * 10^qb (decimal big integers)
func _big_cmp_scaled(a, qa, b, qb):
	if qa > qb:
		var z = []
		for _k in range(qa - qb):
			z.append(0)
		return _big_cmp(z + a, b)
	if qb > qa:
		var z = []
		for _k in range(qb - qa):
			z.append(0)
		return _big_cmp(a, z + b)
	return _big_cmp(a, b)


func _slow_float(digits, q):
	var nd = digits.length()
	if nd + q > 311:
		return INF
	if nd + q < -325:
		return 0.0
	var head = digits.substr(0, min(nd, 17))
	var qh = q + (nd - head.length())
	var c = float(int(head)) * pow(10.0, qh)
	if is_inf(c):
		c = 1.7976931348623157e308
	if c == 0.0:
		c = 5e-324
	var d = []
	for i in range(nd - 1, -1, -1):
		d.append(digits.ord_at(i) - 48)
	for _step in range(200):
		var iv = _interval(c)
		var cl = _big_cmp_scaled(d, q, iv[0], iv[3])
		var ch = _big_cmp_scaled(d, q, iv[2], iv[3])
		if (cl > 0 or (cl == 0 and iv[4])) and (ch < 0 or (ch == 0 and iv[4])):
			return c
		var bits = _bits_of(c)
		if cl <= 0:
			if bits <= 1:
				return 0.0 if cl < 0 else c
			c = _of_bits(bits - 1)
		else:
			if bits >= 0x7FEFFFFFFFFFFFFF:
				return INF
			c = _of_bits(bits + 1)
	return c


# Python `a == n` for a number n (bools equal 0 / 1, other types never equal).
func eq_num(a, n):
	match typeof(a):
		TYPE_INT, TYPE_REAL:
			return a == n
		TYPE_BOOL:
			return (1 if a else 0) == n
	return false


# A value as Python receives it through JSON.print: an integral float below 9e15 as an int (printed without a
# decimal point), an Object reference as its text. A null one (the game's move data can hold one, e.g. Ninja
# QuickSlash's Attack name) is the string "[Object:null]", as JSON.print writes it, the records hold it and the
# training data keeps it so, not None. Anything else unchanged.
func py_value(v):
	match typeof(v):
		TYPE_REAL:
			if not is_nan(v) and not is_inf(v) and v == floor(v) and abs(v) < 9.0e15:
				return int(v)
		TYPE_OBJECT:
			if v == null or not is_instance_valid(v):
				return "[Object:null]"
			return str(v)
	return v


# type(v).__name__ for the values a candidate's data can hold.
func type_name(v):
	v = py_value(v)
	match typeof(v):
		TYPE_NIL:
			return "NoneType"
		TYPE_BOOL:
			return "bool"
		TYPE_INT:
			return "int"
		TYPE_REAL:
			return "float"
		TYPE_STRING:
			return "str"
		TYPE_ARRAY:
			return "list"
		TYPE_DICTIONARY:
			return "dict"
	return "str"  # anything else reaches Python as its JSON text


# str(v)
func py_str(v):
	v = py_value(v)
	match typeof(v):
		TYPE_NIL:
			return "None"
		TYPE_BOOL:
			return "True" if v else "False"
		TYPE_INT:
			return str(v)
		TYPE_REAL:
			return float_repr(v, false)
		TYPE_STRING:
			return v
	return json_dumps(v, false, ", ", ": ")


# repr(float); json=true gives json.dumps' NaN / Infinity spellings. CPython's repr is the shortest decimal that
# reads back as the same double (the nearest one when several), in fixed notation for 1e-4 <= |x| < 1e16. The
# game's own string-to-float parser is not correctly rounded, so this works on the double's exact value in
# decimal big integers instead of reading strings back.
func float_repr(x, json):
	if is_nan(x):
		return "NaN" if json else "nan"
	if is_inf(x):
		if x > 0:
			return "Infinity" if json else "inf"
		return "-Infinity" if json else "-inf"
	var bits = _bits_of(x)
	var neg = (bits >> 63) & 1 == 1
	var eb = (bits >> 52) & 0x7FF
	var frac = bits & 0xFFFFFFFFFFFFF
	if eb == 0 and frac == 0:
		return "-0.0" if neg else "0.0"
	var mant = frac
	var e2 = -1074
	if eb != 0:
		mant = frac | (1 << 52)
		e2 = eb - 1075
	# x = mant * 2^e2; at four times the resolution the rounding interval [lo, hi] around 4 * mant is integral
	var lo_gap = 1 if (frac == 0 and eb > 1) else 2  # the next double down is half as far at a power of two
	var even = mant % 2 == 0
	var big = [_big(4 * mant - lo_gap), _big(4 * mant), _big(4 * mant + 2)]
	var k = e2 - 2
	var q = 0  # decimal exponent: value = N * 10^q
	if k >= 0:
		for j in range(3):
			_big_mul_pow(big[j], 2, k)
	else:
		for j in range(3):
			_big_mul_pow(big[j], 5, -k)
		q = k
	var lo = big[0]
	var xv = big[1]
	var hi = big[2]
	var n = xv.size()
	var digits = []
	var exp10 = 0
	for d in range(1, n + 1):
		var t = n - d
		var cands = [_big_round_to(xv, t, -1), _big_round_to(xv, t, 1)]
		var best = null
		var best_dist = null
		for c in cands:
			var cl = _big_cmp(c, lo)
			var ch = _big_cmp(c, hi)
			if (cl > 0 or (cl == 0 and even)) and (ch < 0 or (ch == 0 and even)):
				var dist = _big_absdiff_cmp_key(c, xv)
				if best == null or _big_cmp(dist, best_dist) < 0:
					best = c
					best_dist = dist
		if best != null:
			digits = best
			exp10 = q
			break
	# strip trailing zeros (little-endian digits)
	var lead = 0
	while lead < digits.size() - 1 and digits[lead] == 0:
		lead += 1
		exp10 += 1
	var ds = ""
	for i in range(digits.size() - 1, lead - 1, -1):
		ds += str(digits[i])
	var sci = ds.length() - 1 + exp10
	var out = ""
	if sci >= -4 and sci < 16:
		if exp10 >= 0:
			out = ds + "0".repeat(exp10) + ".0"
		elif sci >= 0:
			out = ds.substr(0, sci + 1) + "." + ds.substr(sci + 1)
		else:
			out = "0." + "0".repeat(-sci - 1) + ds
	else:
		out = ds.substr(0, 1) + ("." + ds.substr(1) if ds.length() > 1 else "") + "e" + ("+" if sci >= 0 else "-") + ("%02d" % abs(sci))
	return ("-" if neg else "") + out


# Decimal big integers: little-endian digit arrays.
func _big(v):
	var out = []
	if v == 0:
		out.append(0)
	while v > 0:
		out.append(v % 10)
		v = v / 10
	return out


func _big_mul_pow(a, f, times):
	for _k in range(times):
		var carry = 0
		for i in range(a.size()):
			var v = a[i] * f + carry
			a[i] = v % 10
			carry = v / 10
		while carry > 0:
			a.append(carry % 10)
			carry = carry / 10


func _big_trim(a):
	while a.size() > 1 and a[a.size() - 1] == 0:
		a.pop_back()
	return a


func _big_cmp(a, b):
	a = _big_trim(a.duplicate())
	b = _big_trim(b.duplicate())
	if a.size() != b.size():
		return -1 if a.size() < b.size() else 1
	for i in range(a.size() - 1, -1, -1):
		if a[i] != b[i]:
			return -1 if a[i] < b[i] else 1
	return 0


# a rounded down (dir -1) or up (dir 1) to a multiple of 10^t
func _big_round_to(a, t, dir):
	var out = a.duplicate()
	var any = false
	for i in range(min(t, out.size())):
		if out[i] != 0:
			any = true
		out[i] = 0
	if dir > 0 and any:
		var i = t
		while true:
			if i >= out.size():
				out.append(1)
				break
			if out[i] == 9:
				out[i] = 0
				i += 1
			else:
				out[i] += 1
				break
	return out


# |a - b| as a big integer
func _big_absdiff_cmp_key(a, b):
	var x = a
	var y = b
	if _big_cmp(a, b) < 0:
		x = b
		y = a
	var out = []
	var borrow = 0
	for i in range(x.size()):
		var v = x[i] - borrow - (y[i] if i < y.size() else 0)
		borrow = 0
		if v < 0:
			v += 10
			borrow = 1
		out.append(v)
	return _big_trim(out)


func _json_str(s):
	var out = "\""
	for i in range(s.length()):
		var c = s.ord_at(i)
		if c == 34:
			out += "\\\""
		elif c == 92:
			out += "\\\\"
		elif c == 10:
			out += "\\n"
		elif c == 13:
			out += "\\r"
		elif c == 9:
			out += "\\t"
		elif c == 8:
			out += "\\b"
		elif c == 12:
			out += "\\f"
		elif c < 32 or c > 126:
			out += "\\u%04x" % c
		else:
			out += s[i]
	return out + "\""


func _json_key(k):
	k = py_value(k)
	match typeof(k):
		TYPE_STRING:
			return k
		TYPE_BOOL:
			return "true" if k else "false"
		TYPE_NIL:
			return "null"
		TYPE_INT:
			return str(k)
		TYPE_REAL:
			return float_repr(k, true)
	return str(k)


# json.dumps(v, sort_keys=sort_keys, separators=(item_sep, key_sep)) with ensure_ascii.
func json_dumps(v, sort_keys, item_sep, key_sep):
	v = py_value(v)
	match typeof(v):
		TYPE_NIL:
			return "null"
		TYPE_BOOL:
			return "true" if v else "false"
		TYPE_INT:
			return str(v)
		TYPE_REAL:
			return float_repr(v, true)
		TYPE_STRING:
			return _json_str(v)
		TYPE_ARRAY:
			var parts = []
			for x in v:
				parts.append(json_dumps(x, sort_keys, item_sep, key_sep))
			return "[" + PoolStringArray(parts).join(item_sep) + "]"
		TYPE_DICTIONARY:
			var keys = v.keys()
			if sort_keys:
				keys = keys.duplicate()
				keys.sort()
			var parts = []
			for k in keys:
				parts.append(_json_str(_json_key(k)) + key_sep + json_dumps(v[k], sort_keys, item_sep, key_sep))
			return "{" + PoolStringArray(parts).join(item_sep) + "}"
	return _json_str(str(v))


func hypot(x, y):
	return sqrt(x * x + y * y)


# A stable sort of indices 0..n-1 by keys[i] (Python's sorted(key=...)): ties keep their order.
func stable_order(keys):
	var idx = []
	for i in range(keys.size()):
		idx.append([keys[i], i])
	idx.sort_custom(self, "_lt_key_index")
	var out = []
	for e in idx:
		out.append(e[1])
	return out


func _lt_key_index(a, b):
	if a[0] < b[0]:
		return true
	if b[0] < a[0]:
		return false
	return a[1] < b[1]
