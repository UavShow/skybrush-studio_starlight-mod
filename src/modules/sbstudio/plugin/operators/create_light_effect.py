from uuid import uuid4
from pathlib import Path
import json
import os
from bpy.props import FloatVectorProperty

import bpy
from bpy.props import IntProperty, StringProperty

from .base import LightEffectOperator

__all__ = (
    "ChangeLightEffectGroupPageOperator",
    "CreateLightEffectOperator",
    "SelectLightEffectOperator",
    "SetLightEffectAttachmentOperator",
)


class ChangeLightEffectGroupPageOperator(LightEffectOperator):
    bl_idname = "skybrush.change_light_effect_group_page"
    bl_label = "Change Light Effect Group Page"
    bl_description = "Shows the previous or next storyboard sections"

    step = IntProperty(default=1, options={"HIDDEN", "SKIP_SAVE"})

    def execute_on_light_effect_collection(self, light_effects, context):
        page_size = 8
        group_count = sum(not s.group_removed for s in context.scene.skybrush.storyboard.entries_or_transitions)
        last_page = max(0, (group_count - 1) // page_size)
        current_page = min(light_effects.group_page, last_page)
        light_effects.group_page = max(0, min(last_page, current_page + self.step))
        return {"FINISHED"}


class CreateLightEffectOperator(LightEffectOperator):


    bl_idname = "skybrush.create_light_effect"
    bl_label = "Create Light Effect"
    bl_description = "Creates a new light effect at the end of the effect list."

    storyboard_section = StringProperty(
        name="Storyboard section",
        description="Storyboard formation or transition to attach the new effect to",
        default="",
        options={"HIDDEN", "SKIP_SAVE"},
    )

    def execute_on_light_effect_collection(self, light_effects, context):
        sections = context.scene.skybrush.storyboard.entries_or_transitions
        group = light_effects.loose_groups.get(self.storyboard_section)
        section = sections.get(self.storyboard_section)
        name = "Untitled"
        if group or section:
            prefix = (group or section).display_name or self.storyboard_section
            names = {effect.name for effect in light_effects.entries}
            number = 1
            while f"{prefix}_{number}" in names:
                number += 1
            name = f"{prefix}_{number}"
            (group or section).expanded = True
        entry = light_effects.append_new_entry(name=name, select=True)
        if group:
            entry.loose_group = group.name
            return {"FINISHED"}
        if self.storyboard_section:
            entry.storyboard_entry_or_transition_selection = self.storyboard_section
        return {"FINISHED"}


class SelectLightEffectOperator(LightEffectOperator):
    bl_idname = "skybrush.select_light_effect"
    bl_label = "Select Light Effect"
    bl_description = "Selects this light effect for editing"

    index = IntProperty(options={"HIDDEN", "SKIP_SAVE"})

    def execute_on_light_effect_collection(self, light_effects, context):
        if 0 <= self.index < len(light_effects.entries):
            light_effects.active_entry_index = self.index
            return {"FINISHED"}
        return {"CANCELLED"}


class SetLightEffectAttachmentOperator(LightEffectOperator):
    bl_idname = "skybrush.set_light_effect_attachment"
    bl_label = "Attach Light Effect"
    bl_description = "Attaches the selected light effect to this storyboard section"

    storyboard_section = StringProperty(
        name="Storyboard section",
        default="",
        options={"HIDDEN", "SKIP_SAVE"},
    )

    def execute_on_light_effect_collection(self, light_effects, context):
        entry = light_effects.active_entry
        if entry is None or entry.is_global_transition:
            return {"CANCELLED"}

        entry.storyboard_entry_or_transition_selection = self.storyboard_section
        return {"FINISHED"}

class RemoveLightGroupOperator(LightEffectOperator):
    bl_idname = "skybrush.remove_light_group"
    bl_label = "Remove Empty Light Group"
    section = StringProperty()

    def execute_on_light_effect_collection(self, light_effects, context):
        sections = context.scene.skybrush.storyboard.entries_or_transitions
        loose = light_effects.loose_groups
        if self.section in loose:
            if any(e.loose_group == self.section for e in light_effects.entries):
                return {"CANCELLED"}
            loose.remove(loose.find(self.section))
        else:
            item = sections.get(self.section)
            if item is None or any(e.storyboard_entry_or_transition_selection == self.section for e in light_effects.entries):
                return {"CANCELLED"}
            item.group_removed = True
        return {"FINISHED"}


class AddLooseGroupOperator(LightEffectOperator):
    bl_idname = "skybrush.add_loose_group"
    bl_label = "Add Unbound Group"
    bl_options = {"UNDO"}

    def execute_on_light_effect_collection(self, light_effects, context):
        group = light_effects.loose_groups.add()
        group.name = uuid4().hex
        group.display_name = f"{bpy.app.translations.pgettext_iface('Unbound Group')} {len(light_effects.loose_groups)}"
        group.expanded = True
        return {"FINISHED"}


class RenameLightGroupOperator(LightEffectOperator):
    bl_idname = "skybrush.rename_light_group"
    bl_label = "Rename Light Group"
    bl_options = {"UNDO"}
    section = StringProperty(options={"HIDDEN"})
    label = StringProperty(name="Group Name")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute_on_light_effect_collection(self, light_effects, context):
        item = light_effects.loose_groups.get(self.section) or context.scene.skybrush.storyboard.entries_or_transitions.get(self.section)
        if not item or not self.label.strip():
            return {"CANCELLED"}
        item.display_name = self.label.strip()
        return {"FINISHED"}


class SyncLightNamesOperator(LightEffectOperator):
    bl_idname = "skybrush.sync_light_names"
    bl_label = "Sync Storyboard Names"
    bl_options = {"UNDO"}

    def execute_on_light_effect_collection(self, light_effects, context):
        context.scene.skybrush.storyboard._regenerate_entries_or_transitions()
        for section in context.scene.skybrush.storyboard.entries_or_transitions:
            section.display_name = ""
        return {"FINISHED"}


class BindLightGroupOperator(LightEffectOperator):
    bl_idname = "skybrush.bind_light_group"
    bl_label = "Bind to Storyboard"
    bl_options = {"UNDO"}
    section = StringProperty(options={"HIDDEN"})
    target = StringProperty(name="Storyboard Section")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        self.layout.prop_search(self, "target", context.scene.skybrush.storyboard, "entries_or_transitions")

    def execute_on_light_effect_collection(self, light_effects, context):
        destination = context.scene.skybrush.storyboard.entries_or_transitions.get(self.target)
        index = light_effects.loose_groups.find(self.section)
        if index < 0 or destination is None:
            return {"CANCELLED"}
        for effect in light_effects.entries:
            if effect.loose_group == self.section:
                effect.storyboard_entry_or_transition_selection = self.target
        destination.group_removed = False
        destination.expanded = True
        light_effects.loose_groups.remove(index)
        return {"FINISHED"}


SWATCHES = (
    ("Red", (1, 0, 0)), ("Yellow", (1, 1, 0)), ("Green", (0, 1, 0)),
    ("Cyan", (0, 1, 1)), ("Blue", (0, 0, 1)), ("Magenta", (1, 0, 1)),
    ("Black", (0, 0, 0)), ("White 80%", (0.8, 0.8, 0.8)),
)


class ApplySwatchOperator(LightEffectOperator):
    bl_idname = "skybrush.apply_light_swatch"
    bl_label = "Apply Light Color"
    bl_options = {"UNDO"}
    index = IntProperty(min=0, max=17)

    def execute_on_light_effect_collection(self, light_effects, context):
        entry = light_effects.active_entry
        if not entry or entry.type != "COLOR_RAMP" or not entry.color_ramp:
            return {"CANCELLED"}
        stops = entry.color_ramp.elements
        # Blender 5.3 ColorBand starts with two shorts: tot and cur.
        # RNA exposes the elements but does not publish the active index.
        from ctypes import c_short
        count, active = (c_short * 2).from_address(entry.color_ramp.as_pointer())
        if count != len(stops) or not 0 <= active < count:
            return {"CANCELLED"}
        stop = stops[active]
        colors = [rgb for _, rgb in SWATCHES] + custom_colors(light_effects)
        if self.index >= len(colors):
            return {"CANCELLED"}
        stop.color = (*colors[self.index], stop.color[3])
        return {"FINISHED"}

def custom_colors(effects):
    values = effects.get("custom_swatch_rgb", ())
    return [tuple(values[i:i+3]) for i in range(0, len(values), 3)]


class AddLightSwatchOperator(LightEffectOperator):
    bl_idname = "skybrush.add_light_swatch"
    bl_label = "Add Custom Color"
    bl_options = {"UNDO"}
    color = FloatVectorProperty(name="Color", subtype="COLOR", size=3, min=0, max=1, default=(1, 1, 1))

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        self.layout.template_color_picker(self, "color")
        self.layout.prop(self, "color")

    def execute_on_light_effect_collection(self, effects, context):
        colors = custom_colors(effects)
        if len(colors) >= 10:
            return {"CANCELLED"}
        effects["custom_swatch_rgb"] = [v for rgb in colors for v in rgb] + list(self.color)
        return {"FINISHED"}


class RemoveLightSwatchOperator(LightEffectOperator):
    bl_idname = "skybrush.remove_light_swatch"
    bl_label = "Remove Custom Color"
    bl_options = {"UNDO"}
    index = IntProperty(min=0)

    def execute_on_light_effect_collection(self, effects, context):
        colors = custom_colors(effects)
        if self.index >= len(colors):
            return {"CANCELLED"}
        colors.pop(self.index)
        if colors:
            effects["custom_swatch_rgb"] = [v for rgb in colors for v in rgb]
        else:
            del effects["custom_swatch_rgb"]
        return {"FINISHED"}


def favorites_dir():
    packaged = Path(bpy.data.filepath).parent
    if bpy.data.filepath and (packaged / "starlight-package.json").is_file():
        return packaged / "favorites"
    return Path(bpy.utils.user_resource("DATAFILES", path="starlight/light-favorites", create=True))


class SaveLightFavoriteOperator(LightEffectOperator):
    bl_idname = "skybrush.save_light_favorite"
    bl_label = "Save Light Effect to Favorites"
    label = StringProperty(name="Name")

    def invoke(self, context, event):
        self.label = context.scene.skybrush.light_effects.active_entry.name
        return context.window_manager.invoke_props_dialog(self)

    def execute_on_light_effect_collection(self, effects, context):
        effect = effects.active_entry
        if not effect or not self.label.strip():
            return {"CANCELLED"}
        title = bpy.path.clean_name(self.label.strip())[:48] or "Effect"
        path = favorites_dir() / f"{title}--{uuid4().hex}.blend"
        temp = path.with_suffix(".tmp")
        carrier = bpy.data.collections.new("Starlight Favorite")
        try:
            data = effect.as_dict()
            for key in ("storyboardEntryOrTransition", "markerMapping", "useMarkerRange",
                        "isGlobalTransition", "meshName", "mappingCameraName", "texture"):
                data.pop(key, None)
            for key in ("colorFunction", "outputFunction", "outputFunctionY"):
                if data[key].get("path"):
                    data[key]["path"] = bpy.path.abspath(data[key]["path"])
            carrier["settings"] = json.dumps(data)
            carrier["title"] = self.label.strip()
            carrier["texture"] = effect.texture
            for key, obj in (("mesh", effect.mesh), ("camera", effect.mapping_camera)):
                if obj:
                    carrier[key] = obj
                    if obj.name not in carrier.objects:
                        carrier.objects.link(obj)
            bpy.data.libraries.write(str(temp), {carrier}, path_remap="ABSOLUTE", compress=True)
            os.replace(temp, path)
        except (RuntimeError, OSError, ValueError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        finally:
            bpy.data.collections.remove(carrier)
            temp.unlink(missing_ok=True)
        return {"FINISHED"}


class DeleteLightFavoriteOperator(LightEffectOperator):
    bl_idname = "skybrush.delete_light_favorite"
    bl_label = "Delete Favorite"
    bl_description = "Delete this saved favorite"

    filename = StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    kind = StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute_on_light_effect_collection(self, effects, context):
        if (self.kind not in {"EFFECT", "GROUP"} or
                Path(self.filename).name != self.filename or
                not self.filename.endswith(".blend")):
            return {"CANCELLED"}
        folder = favorites_dir()
        if self.kind == "GROUP":
            folder = folder / "groups"
        try:
            (folder / self.filename).unlink()
        except OSError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, bpy.app.translations.pgettext_iface("Favorite deleted"))
        return {"FINISHED"}


class LoadLightFavoriteOperator(LightEffectOperator):
    bl_idname = "skybrush.load_light_favorite"
    bl_label = "Light Effect Favorites"
    bl_options = {"UNDO"}
    section = StringProperty(options={"HIDDEN"})
    filename = StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def invoke(self, context, event):
        if self.filename:
            return self.execute(context)
        return context.window_manager.invoke_popup(self, width=340)

    def draw(self, context):
        files = sorted(favorites_dir().glob("*.blend"))
        if not files:
            self.layout.label(text="No saved light effects")
        for path in files:
            row = self.layout.row(align=True)
            op = row.operator(self.bl_idname, text=path.stem.rsplit("--", 1)[0], icon="SOLO_ON")
            op.section = self.section
            op.filename = path.name
            delete = row.operator(DeleteLightFavoriteOperator.bl_idname, text="", icon="TRASH")
            delete.filename, delete.kind = path.name, "EFFECT"

    def execute_on_light_effect_collection(self, effects, context):
        if Path(self.filename).name != self.filename or not self.filename.endswith(".blend"):
            return {"CANCELLED"}
        scene = context.scene
        group = scene.skybrush.storyboard.entries_or_transitions.get(self.section)
        loose = effects.loose_groups.get(self.section)
        if not group and not loose:
            return {"CANCELLED"}
        carrier = None
        entry = None
        try:
            with bpy.data.libraries.load(str(favorites_dir() / self.filename), link=False) as (src, dst):
                dst.collections = [next(n for n in src.collections if n.startswith("Starlight Favorite"))]
            carrier = dst.collections[0]
            data = json.loads(carrier["settings"])
            title = carrier["title"]
            name = title
            i = 1
            while name in effects.entries:
                name = f"{title}_{i}"
                i += 1
            entry = effects.append_new_entry(name=name, select=True)
            entry.update_from_dict(data)
            default_texture = entry.texture
            entry.texture = carrier["texture"]
            if not default_texture.users:
                bpy.data.textures.remove(default_texture)
            entry.mesh = carrier.get("mesh")
            entry.mapping_camera = carrier.get("camera")
            if group:
                entry.storyboard_entry_or_transition_selection = group.name
            else:
                entry.loose_group = loose.name
                entry.frame_start = scene.frame_current
            (group or loose).expanded = True
            if carrier.objects:
                scene.collection.children.link(carrier)
                carrier.name = title
                carrier = None
            return {"FINISHED"}
        except (RuntimeError, OSError, ValueError, KeyError, StopIteration, TypeError) as exc:
            if entry:
                effects.remove_active_entry()
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        finally:
            if carrier:
                bpy.data.collections.remove(carrier)

class SaveGroupFavoriteOperator(LightEffectOperator):
    bl_idname = "skybrush.save_group_favorite"
    bl_label = "Save Group to Favorites"
    section = StringProperty()

    def execute_on_light_effect_collection(self, effects, context):
        members = [e for e in effects.entries if self.section in
                   (e.storyboard_entry_or_transition_selection, e.loose_group) and self.section]
        if not members:
            return {"CANCELLED"}
        g = effects.loose_groups.get(self.section) or context.scene.skybrush.storyboard.entries_or_transitions.get(self.section)
        title = g.display_name or g.name
        holder = bpy.data.scenes.new("Starlight Group")
        try:
            dest = holder.skybrush.light_effects
            for source in members:
                e = dest.append_new_entry(name=source.name)
                e.update_from(source)
                e.storyboard_entry_or_transition_selection = ""
                e.frame_start, e.duration = source.frame_start, source.duration
                e.texture = source.texture
            folder = favorites_dir() / "groups"
            folder.mkdir(exist_ok=True)
            path = folder / f"{bpy.path.clean_name(title)[:48]}--{uuid4().hex}.blend"
            bpy.data.libraries.write(str(path), {holder}, path_remap="ABSOLUTE", compress=True)
        finally:
            bpy.data.scenes.remove(holder)
        return {"FINISHED"}


class LoadGroupFavoriteOperator(LightEffectOperator):
    bl_idname = "skybrush.load_group_favorite"
    bl_label = "Insert Favorite Group"
    bl_options = {"UNDO"}
    section = StringProperty()
    filename = StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def invoke(self, context, event):
        return self.execute(context) if self.filename else context.window_manager.invoke_popup(self, width=340)

    def draw(self, context):
        files = sorted((favorites_dir() / "groups").glob("*.blend"))
        if not files:
            self.layout.label(text="No saved light effects")
        for path in files:
            row = self.layout.row(align=True)
            op = row.operator(self.bl_idname, text=path.stem.rsplit("--",1)[0])
            op.section, op.filename = self.section, path.name
            delete = row.operator(DeleteLightFavoriteOperator.bl_idname, text="", icon="TRASH")
            delete.filename, delete.kind = path.name, "GROUP"

    def execute_on_light_effect_collection(self, effects, context):
        if Path(self.filename).name != self.filename or not self.filename.endswith(".blend"):
            return {"CANCELLED"}
        with bpy.data.libraries.load(str(favorites_dir() / "groups" / self.filename)) as (src, dst):
            dst.scenes = src.scenes[:1]
        holder = dst.scenes[0]
        try:
            items = holder.skybrush.light_effects.entries
            group = context.scene.skybrush.storyboard.entries_or_transitions.get(self.section)
            loose = effects.loose_groups.get(self.section)
            if not items or not (group or loose):
                return {"CANCELLED"}
            delta = (group.frame_start if group else context.scene.frame_current) - min(e.frame_start for e in items)
            for source in items:
                e = effects.append_new_entry(name=source.name, select=True)
                e.update_from(source)
                if group:
                    e.storyboard_entry_or_transition_selection = group.name
                else:
                    e.loose_group = loose.name
                e.frame_start, e.duration = source.frame_start + delta, source.duration
                for obj in (e.mesh, e.mapping_camera):
                    if obj and obj.name not in context.scene.objects:
                        context.scene.collection.objects.link(obj)
            (group or loose).expanded = True
        finally:
            bpy.data.scenes.remove(holder)
        return {"FINISHED"}

def media_paths():
    for collection in (bpy.data.images, bpy.data.movieclips, bpy.data.sounds):
        for item in collection:
            if item.filepath and getattr(item, "source", None) not in {"GENERATED", "VIEWER"} and not getattr(item, "packed_file", None):
                yield item, "filepath", item.library
    for scene in bpy.data.scenes:
        if scene.sequence_editor:
            for strip in scene.sequence_editor.strips_all:
                if strip.type == "MOVIE":
                    yield strip, "filepath", None


def checksum(path):
    import hashlib
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class PackShowOperator(LightEffectOperator):
    bl_idname = "skybrush.pack_show"
    bl_label = "Package Project"

    def execute_on_light_effect_collection(self, effects, context):
        import shutil
        import tempfile
        if not bpy.data.filepath:
            self.report({"ERROR"}, "Save the project first")
            return {"CANCELLED"}
        source = Path(bpy.data.filepath)
        root = Path(tempfile.mkdtemp(prefix=source.stem+"-portable-", dir=source.parent))
        changed = []
        manifest = {}
        try:
            for item, prop, lib in media_paths():
                old = getattr(item, prop)
                path = Path(bpy.path.abspath(old, library=lib))
                digest = checksum(path)
                rel = Path("media") / digest / path.name
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.exists():
                    shutil.copy2(path, target)
                manifest[rel.as_posix()] = digest
                changed.append((item, prop, old))
                setattr(item, prop, "//"+rel.as_posix())
            folder = root / "favorites"
            shutil.copytree(favorites_dir(), folder)
            original_ids = set(bpy.data.user_map())
            for path in folder.rglob("*.blend"):
                # Append into a temporary data context so dependencies used only
                # by a favorite get portable paths too.
                with bpy.data.libraries.load(str(path)) as (src, dst):
                    if path.parent.name == "groups":
                        dst.scenes = src.scenes[:1]
                    else:
                        dst.collections = [n for n in src.collections if n.startswith("Starlight Favorite")][:1]
                carriers = set(dst.scenes if path.parent.name == "groups" else dst.collections)
                deps = set(carriers)
                users = bpy.data.user_map()
                while True:
                    extra = {item for item, refs in users.items() if refs & deps} - deps
                    if not extra:
                        break
                    deps.update(extra)
                try:
                    for item, prop, lib in media_paths():
                        if item not in deps or item in original_ids:
                            continue
                        media = Path(bpy.path.abspath(getattr(item, prop), library=lib))
                        digest = checksum(media)
                        target = root/"media"/digest/media.name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        if not target.exists():
                            shutil.copy2(media, target)
                        manifest[target.relative_to(root).as_posix()] = digest
                        setattr(item, prop, "//"+os.path.relpath(target, path.parent).replace(os.sep, "/"))
                    bpy.data.libraries.write(str(path), carriers, path_remap="NONE", compress=True)
                finally:
                    bpy.data.batch_remove(ids=deps - original_ids)
                manifest[path.relative_to(root).as_posix()] = checksum(path)
            (root/"starlight-package.json").write_text(json.dumps(manifest), encoding="utf8")
            bpy.ops.wm.save_as_mainfile(filepath=str(root/source.name), copy=True, relative_remap=False)
        except (RuntimeError, OSError) as exc:
            shutil.rmtree(root)
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        finally:
            for item, prop, old in reversed(changed):
                setattr(item, prop, old)
        self.report({"INFO"}, str(root))
        return {"FINISHED"}


class VerifyShowOperator(LightEffectOperator):
    bl_idname = "skybrush.verify_show"
    bl_label = "Verify and Relink"

    def execute_on_light_effect_collection(self, effects, context):
        import shutil
        root = Path(bpy.data.filepath).parent.resolve()
        try:
            manifest = json.loads((root/"starlight-package.json").read_text(encoding="utf8"))
            for rel, digest in manifest.items():
                path = (root/rel).resolve()
                if not path.is_relative_to(root) or checksum(path) != digest:
                    raise ValueError(rel)
            for item, prop, lib in media_paths():
                current = getattr(item, prop).replace("\\", "/")
                suffix = current[current.rfind("media/"):]
                if suffix in manifest:
                    setattr(item, prop, "//"+suffix)
            for rel in manifest:
                if rel.startswith("favorites/") and rel.endswith(".blend"):
                    target = (favorites_dir()/Path(rel).relative_to("favorites")).resolve()
                    if not target.is_relative_to(favorites_dir().resolve()):
                        raise ValueError(rel)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if not target.exists():
                        shutil.copy2(root/rel, target)
        except (ValueError, OSError, TypeError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Verified {len(manifest)} files")
        return {"FINISHED"}
