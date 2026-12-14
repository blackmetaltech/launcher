@tool
extends EditorPlugin
## Enabling the plugin adds the BM autoload (bm.gd). The games also list it in project.godot, so the editor
## plugin is optional.

func _enable_plugin() -> void:
	add_autoload_singleton("BM", "res://addons/blackmetal/bm.gd")

func _disable_plugin() -> void:
	remove_autoload_singleton("BM")
