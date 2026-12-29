extends Node

const HOTKEY := KEY_F10
const IGNORE := ["GameSmith", "GSTest"]

const C_BG := Color(0.071, 0.082, 0.114, 0.985)
const C_SIDE := Color(0.059, 0.067, 0.094)
const C_CARD := Color(0.094, 0.110, 0.153)
const C_CARD_HI := Color(0.118, 0.141, 0.196)
const C_LINE := Color(0.150, 0.180, 0.240)
const C_TEXT := Color(0.906, 0.914, 0.933)
const C_DIM := Color(0.553, 0.584, 0.651)
const C_ACCENT := Color(0.231, 0.424, 0.941)
const C_LOCK := Color(0.184, 0.561, 0.427)
const C_GOOD := Color(0.373, 0.749, 0.608)

var ui: CanvasLayer
var shown := false
var section := "globals"
var query := ""
var picked := ""
var snapshot := {}
var status := ""
var locks := {}            # "путь|свойство" -> значение

var body: VBoxContainer
var status_lbl: Label
var search_edit: LineEdit
var search_row: Control
var sub_lbl: Label
var nav := {}
var th: Theme


func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	th = _make_theme()
	_build_ui()


func _process(_d: float) -> void:
	for key in locks.keys():
		var parts: PackedStringArray = key.split("|")
		var n := get_node_or_null(NodePath(parts[0]))
		if n == null:
			continue
		if n.get(parts[1]) != locks[key]:
			n.set(parts[1], locks[key])


func _input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed and not event.echo:
		if event.keycode == HOTKEY or (shown and event.keycode == KEY_ESCAPE):
			_toggle()
			get_viewport().set_input_as_handled()


func _box(bg: Color, radius := 7, border := Color(0, 0, 0, 0), pad := 8) -> StyleBoxFlat:
	var s := StyleBoxFlat.new()
	s.bg_color = bg
	s.set_corner_radius_all(radius)
	s.set_content_margin_all(pad)
	s.content_margin_top = pad * 0.6
	s.content_margin_bottom = pad * 0.6
	if border.a > 0:
		s.border_color = border
		s.set_border_width_all(1)
	return s


func _make_theme() -> Theme:
	var t := Theme.new()
	t.default_font_size = 15
	t.set_color("font_color", "Label", C_TEXT)
	t.set_stylebox("normal", "Button", _box(Color(0.133, 0.165, 0.227), 7, Color(0.19, 0.227, 0.306)))
	t.set_stylebox("hover", "Button", _box(Color(0.173, 0.212, 0.282), 7, C_ACCENT))
	t.set_stylebox("pressed", "Button", _box(C_ACCENT, 7, C_ACCENT))
	t.set_stylebox("hover_pressed", "Button", _box(C_ACCENT.lightened(0.1), 7, C_ACCENT))
	t.set_stylebox("focus", "Button", StyleBoxEmpty.new())
	t.set_stylebox("disabled", "Button", _box(Color(0.1, 0.115, 0.15), 7))
	t.set_color("font_color", "Button", Color(0.81, 0.835, 0.89))
	t.set_color("font_hover_color", "Button", Color.WHITE)
	t.set_color("font_pressed_color", "Button", Color.WHITE)
	t.set_color("font_hover_pressed_color", "Button", Color.WHITE)
	t.set_font_size("font_size", "Button", 14)

	t.set_stylebox("normal", "LineEdit", _box(Color(0.047, 0.059, 0.086), 7, Color(0.19, 0.227, 0.306), 10))
	t.set_stylebox("focus", "LineEdit", _box(Color(0.047, 0.059, 0.086), 7, C_ACCENT, 10))
	t.set_color("font_color", "LineEdit", C_TEXT)
	t.set_color("font_placeholder_color", "LineEdit", C_DIM)
	t.set_color("caret_color", "LineEdit", C_TEXT)

	var grab := _box(Color(0.25, 0.29, 0.37), 4)
	t.set_stylebox("grabber", "VScrollBar", grab)
	t.set_stylebox("grabber_highlight", "VScrollBar", _box(Color(0.33, 0.38, 0.48), 4))
	t.set_stylebox("grabber_pressed", "VScrollBar", _box(C_ACCENT, 4))
	t.set_stylebox("scroll", "VScrollBar", _box(Color(0, 0, 0, 0), 4, Color(0, 0, 0, 0), 2))
	return t


func _nav_button_styles(b: Button) -> void:
	b.add_theme_stylebox_override("normal", _box(Color(0, 0, 0, 0), 8, Color(0, 0, 0, 0), 12))
	b.add_theme_stylebox_override("hover", _box(Color(0.102, 0.125, 0.188), 8, Color(0, 0, 0, 0), 12))
	b.add_theme_stylebox_override("pressed", _box(Color(0.165, 0.208, 0.314), 8, Color(0, 0, 0, 0), 12))
	b.add_theme_stylebox_override("hover_pressed", _box(Color(0.165, 0.208, 0.314), 8, Color(0, 0, 0, 0), 12))
	b.add_theme_color_override("font_color", C_DIM)
	b.alignment = HORIZONTAL_ALIGNMENT_LEFT
	b.add_theme_font_size_override("font_size", 15)


const SECTIONS := [
	["", "ИГРА"],
	["globals", "Глобальные объекты"],
	["search", "Поиск значений"],
	["locks", "Замки"],
	["", "ВНУТРЕННОСТИ"],
	["tree", "Дерево сцены"],
	["watch", "Что изменилось"],
	["", "ПРОЧЕЕ"],
	["tools", "Скорость и сведения"],
]


func _build_ui() -> void:
	ui = CanvasLayer.new()
	ui.layer = 128
	ui.visible = false
	add_child(ui)

	var back := ColorRect.new()
	back.color = Color(0.03, 0.04, 0.06, 0.72)
	back.mouse_filter = Control.MOUSE_FILTER_STOP
	ui.add_child(back)

	var win := PanelContainer.new()
	win.theme = th
	win.add_theme_stylebox_override("panel", _box(C_BG, 14, C_LINE, 0))
	win.clip_contents = true
	ui.add_child(win)

	var cols := HBoxContainer.new()
	cols.add_theme_constant_override("separation", 0)
	win.add_child(cols)

	var side := PanelContainer.new()
	side.custom_minimum_size = Vector2(220, 0)
	side.add_theme_stylebox_override("panel", _box(C_SIDE, 14, Color(0, 0, 0, 0), 12))
	cols.add_child(side)
	var sv := VBoxContainer.new()
	sv.add_theme_constant_override("separation", 2)
	side.add_child(sv)
	var logo := Label.new()
	logo.text = "GameSmith"
	logo.add_theme_font_size_override("font_size", 20)
	sv.add_child(logo)
	var eng := Label.new()
	eng.text = "Godot · F10 закрывает"
	eng.add_theme_color_override("font_color", C_DIM)
	eng.add_theme_font_size_override("font_size", 12)
	sv.add_child(eng)
	for s in SECTIONS:
		if s[0] == "":
			var g := Label.new()
			g.text = s[1]
			g.add_theme_color_override("font_color", Color(0.353, 0.388, 0.475))
			g.add_theme_font_size_override("font_size", 11)
			var m := MarginContainer.new()
			m.add_theme_constant_override("margin_top", 14)
			m.add_theme_constant_override("margin_left", 12)
			m.add_child(g)
			sv.add_child(m)
			continue
		var b := Button.new()
		b.text = s[1]
		b.toggle_mode = true
		_nav_button_styles(b)
		b.pressed.connect(_on_section.bind(s[0]))
		sv.add_child(b)
		nav[s[0]] = b

	var main := MarginContainer.new()
	main.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	for side_name in ["margin_left", "margin_right", "margin_top", "margin_bottom"]:
		main.add_theme_constant_override(side_name, 18)
	cols.add_child(main)
	var mv := VBoxContainer.new()
	mv.add_theme_constant_override("separation", 10)
	main.add_child(mv)

	sub_lbl = Label.new()
	sub_lbl.add_theme_font_size_override("font_size", 19)
	mv.add_child(sub_lbl)

	var sr := HBoxContainer.new()
	search_row = sr
	mv.add_child(sr)
	search_edit = LineEdit.new()
	search_edit.placeholder_text = "искать: gold, money, hp, health, level…"
	search_edit.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	search_edit.text_changed.connect(func(t): query = t; _refresh())
	sr.add_child(search_edit)

	var scroll := ScrollContainer.new()
	scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	mv.add_child(scroll)
	body = VBoxContainer.new()
	body.add_theme_constant_override("separation", 6)
	body.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	scroll.add_child(body)

	status_lbl = Label.new()
	status_lbl.add_theme_color_override("font_color", C_DIM)
	status_lbl.add_theme_font_size_override("font_size", 12)
	mv.add_child(status_lbl)


func _toggle() -> void:
	shown = not shown
	ui.visible = shown
	if shown:
		_layout()
		_refresh()
		if search_row.visible:
			search_edit.grab_focus()


func _layout() -> void:
	var vis := get_viewport().get_visible_rect().size
	var win := Vector2(DisplayServer.window_get_size())
	if win.x <= 0 or vis.x <= 0:
		return
	var k: float = vis.x / win.x
	ui.transform = Transform2D.IDENTITY.scaled(Vector2(k, k))
	var back: ColorRect = ui.get_child(0)
	back.position = Vector2.ZERO
	back.size = win
	var w_panel: PanelContainer = ui.get_child(1)
	var size := Vector2(min(1120.0, win.x * 0.94), min(720.0, win.y * 0.92))
	w_panel.set_anchors_preset(Control.PRESET_TOP_LEFT)
	w_panel.custom_minimum_size = size
	w_panel.size = size
	w_panel.position = (win - size) / 2.0


func _on_section(key: String) -> void:
	section = key
	query = ""
	search_edit.text = ""
	_refresh()


func _clear() -> void:
	for c in body.get_children():
		body.remove_child(c)
		c.queue_free()


func _note(text: String) -> Label:
	var l := Label.new()
	l.text = text
	l.add_theme_color_override("font_color", C_DIM)
	l.add_theme_font_size_override("font_size", 13)
	l.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	return l


func _card() -> VBoxContainer:
	var p := PanelContainer.new()
	p.add_theme_stylebox_override("panel", _box(C_CARD, 10, C_LINE, 12))
	body.add_child(p)
	var v := VBoxContainer.new()
	v.add_theme_constant_override("separation", 4)
	p.add_child(v)
	return v


func _heading(parent: Control, text: String, sub := "") -> void:
	var h := HBoxContainer.new()
	var l := Label.new()
	l.text = text
	l.add_theme_font_size_override("font_size", 16)
	h.add_child(l)
	if sub != "":
		var s := Label.new()
		s.text = "  " + sub
		s.add_theme_color_override("font_color", C_DIM)
		s.add_theme_font_size_override("font_size", 12)
		h.add_child(s)
	parent.add_child(h)


func _autoloads() -> Array:
	var out := []
	for c in get_tree().get_root().get_children():
		if c == self or IGNORE.has(String(c.name)):
			continue
		if c.get_script() != null:
			out.append(c)
	return out


func _script_props(node: Object) -> Array:
	var out := []
	if node == null or node.get_script() == null:
		return out
	for p in node.get_property_list():
		if (p.usage & PROPERTY_USAGE_SCRIPT_VARIABLE) == 0:
			continue
		if p.type in [TYPE_BOOL, TYPE_INT, TYPE_FLOAT, TYPE_STRING, TYPE_STRING_NAME]:
			out.append(p.name)
	return out


func _walk(node: Node, depth: int, acc: Array, limit: int) -> void:
	if acc.size() >= limit:
		return
	if node != self and not IGNORE.has(String(node.name)):
		acc.append({"node": node, "depth": depth})
	for c in node.get_children():
		_walk(c, depth + 1, acc, limit)


func _all_nodes(limit := 4000) -> Array:
	var acc := []
	_walk(get_tree().get_root(), 0, acc, limit)
	return acc


func _key(n: Node, prop: String) -> String:
	return str(n.get_path()) + "|" + prop


func _hit(n: Node, prop: String) -> bool:
	var q := query.strip_edges().to_lower()
	return q == "" or prop.to_lower().contains(q) or String(n.name).to_lower().contains(q)


func _kick(n: Node, prop: String) -> void:
	for sig in [prop + "_changed", prop + "_updated", "changed", "stats_changed", "value_changed"]:
		if n.has_signal(sig):
			var args: Array = []
			for s in n.get_signal_list():
				if s.name == sig:
					for _a in s.args:
						args.append(n.get(prop))
			n.callv("emit_signal", [sig] + args)


func _apply(n: Node, prop: String, value) -> void:
	if not is_instance_valid(n):
		status = "узел уже исчез — открой раздел заново"
		return
	n.set(prop, value)       # через сеттер: так срабатывает логика игры
	_kick(n, prop)
	var k := _key(n, prop)
	if locks.has(k):
		locks[k] = value
	status = "%s.%s = %s" % [n.name, prop, str(value)]
	_refresh()


func _set_everywhere(prop: String, value) -> void:
	var count := 0
	for e in _all_nodes():
		var n: Node = e["node"]
		if prop in _script_props(n):
			var cur = n.get(prop)
			if typeof(cur) == typeof(value) or (typeof(cur) in [TYPE_INT, TYPE_FLOAT] and typeof(value) in [TYPE_INT, TYPE_FLOAT]):
				n.set(prop, value)
				_kick(n, prop)
				count += 1
	status = "«%s» = %s записано в %d местах" % [prop, str(value), count]
	_refresh()


func _toggle_lock(n: Node, prop: String) -> void:
	var k := _key(n, prop)
	if locks.has(k):
		locks.erase(k)
		status = "замок снят: " + prop
	else:
		locks[k] = n.get(prop)
		status = "замок: %s держится на %s" % [prop, str(locks[k])]
	_refresh()


func _parse(text: String, cur):
	match typeof(cur):
		TYPE_BOOL: return text.to_lower() in ["1", "true", "да", "on"]
		TYPE_INT: return int(float(text))
		TYPE_FLOAT: return float(text)
		_: return text


func _btn(text: String, cb: Callable, on := false) -> Button:
	var b := Button.new()
	b.text = text
	b.focus_mode = Control.FOCUS_NONE
	if on:
		b.add_theme_stylebox_override("normal", _box(C_LOCK, 7, C_LOCK))
		b.add_theme_color_override("font_color", Color.WHITE)
	b.pressed.connect(cb)
	return b


func _row(parent: Control, n: Node, prop: String, show_node := false) -> void:
	var val = n.get(prop)
	var k := _key(n, prop)
	var p := PanelContainer.new()
	p.add_theme_stylebox_override("panel", _box(C_CARD_HI if locks.has(k) else Color(0, 0, 0, 0), 7, Color(0, 0, 0, 0), 8))
	parent.add_child(p)
	var h := HBoxContainer.new()
	h.add_theme_constant_override("separation", 6)
	p.add_child(h)

	var name_box := VBoxContainer.new()
	name_box.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	name_box.add_theme_constant_override("separation", 0)
	h.add_child(name_box)
	var nl := Label.new()
	nl.text = prop
	nl.clip_text = true
	name_box.add_child(nl)
	if show_node:
		var owner_l := Label.new()
		owner_l.text = String(n.name)
		owner_l.add_theme_color_override("font_color", C_DIM)
		owner_l.add_theme_font_size_override("font_size", 11)
		owner_l.clip_text = true
		name_box.add_child(owner_l)

	var vl := Label.new()
	vl.text = str(val)
	vl.custom_minimum_size = Vector2(90, 0)
	vl.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	vl.add_theme_color_override("font_color", C_GOOD if locks.has(k) else C_DIM)
	vl.clip_text = true
	h.add_child(vl)

	match typeof(val):
		TYPE_BOOL:
			h.add_child(_btn("ДА" if val else "НЕТ", _apply.bind(n, prop, not val), val))
		TYPE_INT, TYPE_FLOAT:
			h.add_child(_btn("−10", func(): _apply(n, prop, n.get(prop) - 10)))
			h.add_child(_btn("+10", func(): _apply(n, prop, n.get(prop) + 10)))
			h.add_child(_btn("×10", func(): _apply(n, prop, n.get(prop) * 10 if n.get(prop) != 0 else 100)))

	var e := LineEdit.new()
	e.text = str(val)
	e.custom_minimum_size = Vector2(96, 0)
	e.text_submitted.connect(func(t): _apply(n, prop, _parse(t, n.get(prop))))
	h.add_child(e)
	h.add_child(_btn("везде", func(): _set_everywhere(prop, n.get(prop))))
	h.add_child(_btn("замок", _toggle_lock.bind(n, prop), locks.has(k)))


const TITLES := {
	"globals": "Глобальные объекты", "search": "Поиск значений", "locks": "Замки",
	"tree": "Дерево сцены", "watch": "Что изменилось", "tools": "Скорость и сведения",
}


func _refresh() -> void:
	for k in nav:
		nav[k].button_pressed = (k == section)
		nav[k].add_theme_color_override("font_color", Color.WHITE if k == section else C_DIM)
	sub_lbl.text = TITLES.get(section, "")
	search_row.visible = section in ["globals", "search", "tree"]
	_clear()
	match section:
		"globals": _draw_globals()
		"search": _draw_search()
		"locks": _draw_locks()
		"tree": _draw_tree()
		"watch": _draw_watch()
		"tools": _draw_tools()
	status_lbl.text = status if status != "" else "Замок держит значение каждый кадр. «Везде» пишет во все узлы с тем же свойством — на случай, если игра хранит копию, например для боя."


func _draw_globals() -> void:
	var autos := _autoloads()
	if autos.is_empty():
		body.add_child(_note("Игра не объявила глобальных объектов. Загляни в «Поиск значений»."))
		return
	body.add_child(_note("Здесь обычно лежат деньги, опыт и прогресс — они живут всю игру и не пропадают при смене уровня."))
	for n in autos:
		var props := _script_props(n).filter(func(p): return _hit(n, p))
		if props.is_empty():
			continue
		var c := _card()
		_heading(c, String(n.name), "%d значений" % props.size())
		for p in props:
			_row(c, n, p)


func _draw_search() -> void:
	if query.strip_edges() == "":
		body.add_child(_note("Введи часть имени — gold, money, hp, health, coins, level, exp. Поиск идёт по всей игре, включая текущий бой и уровень."))
		return
	var c := _card()
	var shown := 0
	for e in _all_nodes():
		var n: Node = e["node"]
		for p in _script_props(n):
			if _hit(n, p):
				_row(c, n, p, true)
				shown += 1
		if shown >= 150:
			break
	if shown == 0:
		body.remove_child(c.get_parent())
		body.add_child(_note("Ничего. Имя может быть другим — раздел «Что изменилось» находит значение по факту изменения."))
	else:
		_heading(c, "Найдено: %d" % shown)
		c.move_child(c.get_child(c.get_child_count() - 1), 0)


func _draw_locks() -> void:
	if locks.is_empty():
		body.add_child(_note("Замков пока нет. Нажми «замок» у любого значения — оно будет держаться, что бы ни делала игра."))
		return
	var c := _card()
	for k in locks.keys():
		var parts: PackedStringArray = k.split("|")
		var n := get_node_or_null(NodePath(parts[0]))
		if n == null:
			var l := _note("%s — узел сейчас не в игре, замок сработает, когда он вернётся" % k)
			c.add_child(l)
			continue
		_row(c, n, parts[1], true)
	body.add_child(_btn("снять все замки", func(): locks.clear(); status = "все замки сняты"; _refresh()))


func _draw_tree() -> void:
	body.add_child(_note("Узлы со скриптами. Нажми на узел, чтобы открыть его значения."))
	var c := _card()
	var shown := 0
	for e in _all_nodes():
		var n: Node = e["node"]
		if n.get_script() == null:
			continue
		if query.strip_edges() != "" and not String(n.name).to_lower().contains(query.to_lower()):
			continue
		var path := str(n.get_path())
		var b := Button.new()
		b.text = "   ".repeat(min(e["depth"], 6)) + ("▾ " if picked == path else "▸ ") + String(n.name) + "   · " + n.get_class()
		b.alignment = HORIZONTAL_ALIGNMENT_LEFT
		_nav_button_styles(b)
		b.add_theme_color_override("font_color", C_TEXT)
		b.pressed.connect(func(): picked = "" if picked == path else path; _refresh())
		c.add_child(b)
		if picked == path:
			for p in _script_props(n):
				_row(c, n, p)
		shown += 1
		if shown >= 300:
			break


func _take_snapshot() -> void:
	snapshot.clear()
	for e in _all_nodes():
		var n: Node = e["node"]
		for p in _script_props(n):
			snapshot[_key(n, p)] = n.get(p)
	status = "слепок снят: %d значений" % snapshot.size()


func _diff() -> Array:
	var out := []
	for e in _all_nodes():
		var n: Node = e["node"]
		for p in _script_props(n):
			var k := _key(n, p)
			if snapshot.has(k) and str(snapshot[k]) != str(n.get(p)):
				out.append({"node": n, "prop": p, "was": snapshot[k]})
	return out


func _draw_watch() -> void:
	body.add_child(_note("Когда не знаешь, как называется значение: сними слепок, потрать деньги или получи урон, вернись сюда."))
	body.add_child(_btn("снять слепок", func(): _take_snapshot(); _refresh()))
	if snapshot.is_empty():
		return
	var d := _diff()
	if d.is_empty():
		body.add_child(_note("С момента слепка ничего не изменилось."))
		return
	var c := _card()
	_heading(c, "Изменилось: %d" % d.size())
	for item in d:
		var was := Label.new()
		was.text = "было " + str(item["was"])
		was.add_theme_color_override("font_color", C_DIM)
		was.add_theme_font_size_override("font_size", 11)
		c.add_child(was)
		_row(c, item["node"], item["prop"], true)


func _draw_tools() -> void:
	var c := _card()
	_heading(c, "Скорость игры", "сейчас ×%s" % str(Engine.time_scale))
	var h := HBoxContainer.new()
	h.add_theme_constant_override("separation", 6)
	c.add_child(h)
	for s in [0.25, 0.5, 1.0, 2.0, 4.0]:
		h.add_child(_btn("×%s" % str(s), func(): Engine.time_scale = s; status = "скорость ×%s" % str(s); _refresh(), is_equal_approx(Engine.time_scale, s)))
	var c2 := _card()
	_heading(c2, "Сведения")
	c2.add_child(_note("Движок: %s\nУзлов в дереве: %d\nГлобальных объектов: %d\nЗамков: %d"
		% [Engine.get_version_info()["string"], _all_nodes().size(), _autoloads().size(), locks.size()]))
	c2.add_child(_note("Значения в обычных узлах пересоздаются при смене уровня и боя. Если правка пропадает — ставь замок или жми «везде»."))
