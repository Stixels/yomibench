extends Node
# Godot 3.5 — HustleBot singleplayer AI mod entry point.
# Loaded by the game's mod loader from <game>/mods/HustleBot.zip or a Steam Workshop item.
# Attaches /root/HustleBot (BotPlay.gd), which adds "Singleplayer (HustleBot)" to the main menu
# and drives HustleBot's seat in matches started there. No script of the game is extended.
# client_side: never alters the online version hash and never acts in online matches, lobbies, or replays.


func _init(_mod_loader = ModLoader):
	pass


func _ready():
	var root = get_tree().root
	if root.get_node_or_null("HustleBot") == null:
		var player = load("res://HustleBot/BotPlay.gd").new()
		player.name = "HustleBot"
		root.call_deferred("add_child", player)
