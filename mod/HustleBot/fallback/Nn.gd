extends Reference
# Dense-layer kernels for the GDScript VM. A layer's weights are PoolColorArray rows (one input's row of output
# weights, 4 outputs per Color): one VM op moves 4 multiply-adds, and an input that is 0 (most raw state features,
# about half of every ReLU layer) costs nothing. Unrolled kernels for 8/12/16/24/32 Colors (32/48/64/96/128 outputs)
# keep accumulators in local variables for maximum GDScript VM speed.

func load_weights(path):
	var f = File.new()
	if f.open(path, File.READ) != OK:
		push_error("cannot open weights " + path)
		return null
	var d = f.get_var()
	f.close()
	return d


# 32 outputs (8 Colors)
func layer8(bias, x, w, stride, off, emb = null, emb_rows = []):
	var a0 = bias[off + 0]
	var a1 = bias[off + 1]
	var a2 = bias[off + 2]
	var a3 = bias[off + 3]
	var a4 = bias[off + 4]
	var a5 = bias[off + 5]
	var a6 = bias[off + 6]
	var a7 = bias[off + 7]
	for i in range(x.size()):
		var v = x[i]
		if v == 0.0:
			continue
		var r = i * stride + off
		a0 += w[r + 0] * v
		a1 += w[r + 1] * v
		a2 += w[r + 2] * v
		a3 += w[r + 3] * v
		a4 += w[r + 4] * v
		a5 += w[r + 5] * v
		a6 += w[r + 6] * v
		a7 += w[r + 7] * v
	for e in emb_rows:
		var r = e * stride + off
		a0 += emb[r + 0]
		a1 += emb[r + 1]
		a2 += emb[r + 2]
		a3 += emb[r + 3]
		a4 += emb[r + 4]
		a5 += emb[r + 5]
		a6 += emb[r + 6]
		a7 += emb[r + 7]
	return [a0, a1, a2, a3, a4, a5, a6, a7]


# 48 outputs (12 Colors)
func layer12(bias, x, w, stride, off, emb = null, emb_rows = []):
	var a0 = bias[off + 0]
	var a1 = bias[off + 1]
	var a2 = bias[off + 2]
	var a3 = bias[off + 3]
	var a4 = bias[off + 4]
	var a5 = bias[off + 5]
	var a6 = bias[off + 6]
	var a7 = bias[off + 7]
	var a8 = bias[off + 8]
	var a9 = bias[off + 9]
	var a10 = bias[off + 10]
	var a11 = bias[off + 11]
	for i in range(x.size()):
		var v = x[i]
		if v == 0.0:
			continue
		var r = i * stride + off
		a0 += w[r + 0] * v
		a1 += w[r + 1] * v
		a2 += w[r + 2] * v
		a3 += w[r + 3] * v
		a4 += w[r + 4] * v
		a5 += w[r + 5] * v
		a6 += w[r + 6] * v
		a7 += w[r + 7] * v
		a8 += w[r + 8] * v
		a9 += w[r + 9] * v
		a10 += w[r + 10] * v
		a11 += w[r + 11] * v
	for e in emb_rows:
		var r = e * stride + off
		a0 += emb[r + 0]
		a1 += emb[r + 1]
		a2 += emb[r + 2]
		a3 += emb[r + 3]
		a4 += emb[r + 4]
		a5 += emb[r + 5]
		a6 += emb[r + 6]
		a7 += emb[r + 7]
		a8 += emb[r + 8]
		a9 += emb[r + 9]
		a10 += emb[r + 10]
		a11 += emb[r + 11]
	return [a0, a1, a2, a3, a4, a5, a6, a7, a8, a9, a10, a11]


# 64 outputs (16 Colors)
func layer16(bias, x, w, stride, off, emb = null, emb_rows = []):
	var a0 = bias[off + 0]
	var a1 = bias[off + 1]
	var a2 = bias[off + 2]
	var a3 = bias[off + 3]
	var a4 = bias[off + 4]
	var a5 = bias[off + 5]
	var a6 = bias[off + 6]
	var a7 = bias[off + 7]
	var a8 = bias[off + 8]
	var a9 = bias[off + 9]
	var a10 = bias[off + 10]
	var a11 = bias[off + 11]
	var a12 = bias[off + 12]
	var a13 = bias[off + 13]
	var a14 = bias[off + 14]
	var a15 = bias[off + 15]
	for i in range(x.size()):
		var v = x[i]
		if v == 0.0:
			continue
		var r = i * stride + off
		a0 += w[r + 0] * v
		a1 += w[r + 1] * v
		a2 += w[r + 2] * v
		a3 += w[r + 3] * v
		a4 += w[r + 4] * v
		a5 += w[r + 5] * v
		a6 += w[r + 6] * v
		a7 += w[r + 7] * v
		a8 += w[r + 8] * v
		a9 += w[r + 9] * v
		a10 += w[r + 10] * v
		a11 += w[r + 11] * v
		a12 += w[r + 12] * v
		a13 += w[r + 13] * v
		a14 += w[r + 14] * v
		a15 += w[r + 15] * v
	for e in emb_rows:
		var r = e * stride + off
		a0 += emb[r + 0]
		a1 += emb[r + 1]
		a2 += emb[r + 2]
		a3 += emb[r + 3]
		a4 += emb[r + 4]
		a5 += emb[r + 5]
		a6 += emb[r + 6]
		a7 += emb[r + 7]
		a8 += emb[r + 8]
		a9 += emb[r + 9]
		a10 += emb[r + 10]
		a11 += emb[r + 11]
		a12 += emb[r + 12]
		a13 += emb[r + 13]
		a14 += emb[r + 14]
		a15 += emb[r + 15]
	return [a0, a1, a2, a3, a4, a5, a6, a7, a8, a9, a10, a11, a12, a13, a14, a15]


# 96 outputs (24 Colors)
func layer24(bias, x, w, stride, off, emb = null, emb_rows = []):
	var a0 = bias[off + 0]
	var a1 = bias[off + 1]
	var a2 = bias[off + 2]
	var a3 = bias[off + 3]
	var a4 = bias[off + 4]
	var a5 = bias[off + 5]
	var a6 = bias[off + 6]
	var a7 = bias[off + 7]
	var a8 = bias[off + 8]
	var a9 = bias[off + 9]
	var a10 = bias[off + 10]
	var a11 = bias[off + 11]
	var a12 = bias[off + 12]
	var a13 = bias[off + 13]
	var a14 = bias[off + 14]
	var a15 = bias[off + 15]
	var a16 = bias[off + 16]
	var a17 = bias[off + 17]
	var a18 = bias[off + 18]
	var a19 = bias[off + 19]
	var a20 = bias[off + 20]
	var a21 = bias[off + 21]
	var a22 = bias[off + 22]
	var a23 = bias[off + 23]
	for i in range(x.size()):
		var v = x[i]
		if v == 0.0:
			continue
		var r = i * stride + off
		a0 += w[r + 0] * v
		a1 += w[r + 1] * v
		a2 += w[r + 2] * v
		a3 += w[r + 3] * v
		a4 += w[r + 4] * v
		a5 += w[r + 5] * v
		a6 += w[r + 6] * v
		a7 += w[r + 7] * v
		a8 += w[r + 8] * v
		a9 += w[r + 9] * v
		a10 += w[r + 10] * v
		a11 += w[r + 11] * v
		a12 += w[r + 12] * v
		a13 += w[r + 13] * v
		a14 += w[r + 14] * v
		a15 += w[r + 15] * v
		a16 += w[r + 16] * v
		a17 += w[r + 17] * v
		a18 += w[r + 18] * v
		a19 += w[r + 19] * v
		a20 += w[r + 20] * v
		a21 += w[r + 21] * v
		a22 += w[r + 22] * v
		a23 += w[r + 23] * v
	for e in emb_rows:
		var r = e * stride + off
		a0 += emb[r + 0]
		a1 += emb[r + 1]
		a2 += emb[r + 2]
		a3 += emb[r + 3]
		a4 += emb[r + 4]
		a5 += emb[r + 5]
		a6 += emb[r + 6]
		a7 += emb[r + 7]
		a8 += emb[r + 8]
		a9 += emb[r + 9]
		a10 += emb[r + 10]
		a11 += emb[r + 11]
		a12 += emb[r + 12]
		a13 += emb[r + 13]
		a14 += emb[r + 14]
		a15 += emb[r + 15]
		a16 += emb[r + 16]
		a17 += emb[r + 17]
		a18 += emb[r + 18]
		a19 += emb[r + 19]
		a20 += emb[r + 20]
		a21 += emb[r + 21]
		a22 += emb[r + 22]
		a23 += emb[r + 23]
	return [a0, a1, a2, a3, a4, a5, a6, a7, a8, a9, a10, a11, a12, a13, a14, a15, a16, a17, a18, a19, a20, a21, a22, a23]


# 128 outputs (32 Colors)
func layer32(bias, x, w, stride, off, emb = null, emb_rows = []):
	var a0 = bias[off + 0]
	var a1 = bias[off + 1]
	var a2 = bias[off + 2]
	var a3 = bias[off + 3]
	var a4 = bias[off + 4]
	var a5 = bias[off + 5]
	var a6 = bias[off + 6]
	var a7 = bias[off + 7]
	var a8 = bias[off + 8]
	var a9 = bias[off + 9]
	var a10 = bias[off + 10]
	var a11 = bias[off + 11]
	var a12 = bias[off + 12]
	var a13 = bias[off + 13]
	var a14 = bias[off + 14]
	var a15 = bias[off + 15]
	var a16 = bias[off + 16]
	var a17 = bias[off + 17]
	var a18 = bias[off + 18]
	var a19 = bias[off + 19]
	var a20 = bias[off + 20]
	var a21 = bias[off + 21]
	var a22 = bias[off + 22]
	var a23 = bias[off + 23]
	var a24 = bias[off + 24]
	var a25 = bias[off + 25]
	var a26 = bias[off + 26]
	var a27 = bias[off + 27]
	var a28 = bias[off + 28]
	var a29 = bias[off + 29]
	var a30 = bias[off + 30]
	var a31 = bias[off + 31]
	for i in range(x.size()):
		var v = x[i]
		if v == 0.0:
			continue
		var r = i * stride + off
		a0 += w[r + 0] * v
		a1 += w[r + 1] * v
		a2 += w[r + 2] * v
		a3 += w[r + 3] * v
		a4 += w[r + 4] * v
		a5 += w[r + 5] * v
		a6 += w[r + 6] * v
		a7 += w[r + 7] * v
		a8 += w[r + 8] * v
		a9 += w[r + 9] * v
		a10 += w[r + 10] * v
		a11 += w[r + 11] * v
		a12 += w[r + 12] * v
		a13 += w[r + 13] * v
		a14 += w[r + 14] * v
		a15 += w[r + 15] * v
		a16 += w[r + 16] * v
		a17 += w[r + 17] * v
		a18 += w[r + 18] * v
		a19 += w[r + 19] * v
		a20 += w[r + 20] * v
		a21 += w[r + 21] * v
		a22 += w[r + 22] * v
		a23 += w[r + 23] * v
		a24 += w[r + 24] * v
		a25 += w[r + 25] * v
		a26 += w[r + 26] * v
		a27 += w[r + 27] * v
		a28 += w[r + 28] * v
		a29 += w[r + 29] * v
		a30 += w[r + 30] * v
		a31 += w[r + 31] * v
	for e in emb_rows:
		var r = e * stride + off
		a0 += emb[r + 0]
		a1 += emb[r + 1]
		a2 += emb[r + 2]
		a3 += emb[r + 3]
		a4 += emb[r + 4]
		a5 += emb[r + 5]
		a6 += emb[r + 6]
		a7 += emb[r + 7]
		a8 += emb[r + 8]
		a9 += emb[r + 9]
		a10 += emb[r + 10]
		a11 += emb[r + 11]
		a12 += emb[r + 12]
		a13 += emb[r + 13]
		a14 += emb[r + 14]
		a15 += emb[r + 15]
		a16 += emb[r + 16]
		a17 += emb[r + 17]
		a18 += emb[r + 18]
		a19 += emb[r + 19]
		a20 += emb[r + 20]
		a21 += emb[r + 21]
		a22 += emb[r + 22]
		a23 += emb[r + 23]
		a24 += emb[r + 24]
		a25 += emb[r + 25]
		a26 += emb[r + 26]
		a27 += emb[r + 27]
		a28 += emb[r + 28]
		a29 += emb[r + 29]
		a30 += emb[r + 30]
		a31 += emb[r + 31]
	return [a0, a1, a2, a3, a4, a5, a6, a7, a8, a9, a10, a11, a12, a13, a14, a15, a16, a17, a18, a19, a20, a21, a22, a23, a24, a25, a26, a27, a28, a29, a30, a31]


func layer_colors(bias, x, w, stride, off, n4, emb = null, emb_rows = []):
	match n4:
		8:
			return layer8(bias, x, w, stride, off, emb, emb_rows)
		12:
			return layer12(bias, x, w, stride, off, emb, emb_rows)
		16:
			return layer16(bias, x, w, stride, off, emb, emb_rows)
		24:
			return layer24(bias, x, w, stride, off, emb, emb_rows)
		32:
			return layer32(bias, x, w, stride, off, emb, emb_rows)
	var acc = []
	var rem = n4
	var cur = off
	while rem >= 32:
		acc += layer32(bias, x, w, stride, cur, emb, emb_rows)
		cur += 32
		rem -= 32
	if rem == 24:
		acc += layer24(bias, x, w, stride, cur, emb, emb_rows)
		rem = 0
	elif rem == 16:
		acc += layer16(bias, x, w, stride, cur, emb, emb_rows)
		rem = 0
	elif rem == 12:
		acc += layer12(bias, x, w, stride, cur, emb, emb_rows)
		rem = 0
	elif rem == 8:
		acc += layer8(bias, x, w, stride, cur, emb, emb_rows)
		rem = 0
	if rem > 0:
		var tail = []
		tail.resize(rem)
		for j in range(rem):
			tail[j] = bias[cur + j]
		for i in range(x.size()):
			var v = x[i]
			if v == 0.0:
				continue
			var r = i * stride + cur
			for j in range(rem):
				tail[j] += w[r + j] * v
		for e in emb_rows:
			var r = e * stride + cur
			for j in range(rem):
				tail[j] += emb[r + j]
		acc += tail
	return acc


func relu(acc):
	var out = PoolRealArray()
	out.resize(acc.size() * 4)
	var k = 0
	for c in acc:
		out[k] = c.r if c.r > 0.0 else 0.0
		out[k + 1] = c.g if c.g > 0.0 else 0.0
		out[k + 2] = c.b if c.b > 0.0 else 0.0
		out[k + 3] = c.a if c.a > 0.0 else 0.0
		k += 4
	return out


func dense_relu(x, w, b, emb = null, emb_rows = []):
	var n4 = b.size()
	return relu(layer_colors(b, x, w, n4, 0, n4, emb, emb_rows))


func dot(x, w):
	var s = 0.0
	for i in range(x.size()):
		s += x[i] * w[i]
	return s
