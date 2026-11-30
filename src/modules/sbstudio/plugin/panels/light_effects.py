import bpy
from bpy.types import Menu, Panel

translate = bpy.app.translations.pgettext_iface
from sbstudio.plugin.model.light_effects import (
    effect_type_supports_randomization,
    output_type_is_experimental,
    output_type_supports_mapping_mode,
)
from sbstudio.plugin.operators import (
    ChangeLightEffectGroupPageOperator,
    AddLightSwatchOperator,
    RemoveLightSwatchOperator,
    SaveLightFavoriteOperator,
    LoadLightFavoriteOperator,
    SaveGroupFavoriteOperator,
    LoadGroupFavoriteOperator,
    PackShowOperator,
    VerifyShowOperator,
    AddLooseGroupOperator,
    RenameLightGroupOperator,
    SyncLightNamesOperator,
    BindLightGroupOperator,
    RemoveLightGroupOperator,
    SetLightEffectAttachmentOperator,
    CreateLightEffectOperator,
    CreateOrSelectGlobalLightEffectOperator,
    DuplicateLightEffectOperator,
    ExportLightEffectsOperator,
    ImportLightEffectsOperator,
    MoveLightEffectDownOperator,
    MoveLightEffectUpOperator,
    RemoveLightEffectOperator,
    SetLightEffectEndFrameOperator,
    SetLightEffectStartFrameOperator,
)
from sbstudio.plugin.operators.invalidate_light_effect_pixel_cache import (
    InvalidateLightEffectPixelCacheOperator,
)
from sbstudio.plugin.utils.warnings import draw_experimental_feature_warning


from bpy.utils import previews
from sbstudio.plugin.operators.create_light_effect import ApplySwatchOperator, SWATCHES, custom_colors

_swatch_icons = None


def register_swatches():
    global _swatch_icons
    _swatch_icons = previews.new()
    for name, rgb in SWATCHES:
        preview = _swatch_icons.new(name)
        preview.icon_size = (16, 16)
        preview.icon_pixels_float = (*rgb, 1.0) * 256


def unregister_swatches():
    global _swatch_icons
    if _swatch_icons is not None:
        previews.remove(_swatch_icons)
        _swatch_icons = None


class LightEffectAttachmentMenu(Menu):
    bl_idname = "SKYBRUSH_MT_light_effect_attachment"
    bl_label = "Attach to"

    def draw(self, context):
        layout = self.layout
        light_effects = context.scene.skybrush.light_effects
        active_entry = light_effects.active_entry
        selected = (
            active_entry.storyboard_entry_or_transition_selection
            if active_entry is not None
            else ""
        )

        clear = layout.operator(
            SetLightEffectAttachmentOperator.bl_idname,
            text="None",
            icon="CHECKMARK" if not selected else "NONE",
        )
        clear.storyboard_section = ""
        layout.separator()

        # Draw the items ourselves because Blender 5.2 sorts prop_search
        # results alphabetically instead of preserving collection order.
        for section in context.scene.skybrush.storyboard.entries_or_transitions:
            if section.group_removed:
                continue
            item = layout.operator(
                SetLightEffectAttachmentOperator.bl_idname,
                text=section.display_name or section.name,
                translate=False,
                icon="CHECKMARK" if section.name == selected else "NONE",
            )
            item.storyboard_section = section.name


class LightEffectsPanel(Panel):
    """Custom Blender panel that allows the user to specify the list of light
    effects that are calculated on-demand when navigating to the appropriate
    frames (instead of using keyframes).
    """

    bl_idname = "OBJECT_PT_LightEffectsPanel"
    bl_label = "Light Effects"

    # The following three settings determine that the light effects panel gets
    # added to the sidebar of the 3D view
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "LEDs"

    @classmethod
    def poll(cls, context):
        return context.scene.skybrush.light_effects

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False

        scene = context.scene
        light_effects = scene.skybrush.light_effects
        if not light_effects:
            return

        tools = layout.row(align=True)
        tools.operator(PackShowOperator.bl_idname)
        tools.operator(VerifyShowOperator.bl_idname)

        # Add light effects toggle
        light_effects = scene.skybrush.light_effects
        if light_effects:
            row = layout.row()
            row.use_property_split = False
            row.prop(light_effects, "enabled", text="Enable light effects")

        row = layout.split(factor=0.5)
        row.operator(ImportLightEffectsOperator.bl_idname, text="Import...")
        row.operator(ExportLightEffectsOperator.bl_idname, text="Export...")

        row = layout.split(factor=0.5)
        row.use_property_split = False
        row.operator(AddLooseGroupOperator.bl_idname, icon="ADD")
        row.prop(light_effects, "legacy_list", toggle=True,
                 text="Switch to New Light List" if light_effects.legacy_list else "Switch to Legacy Light Effects List")
        if light_effects.legacy_list:
            row = layout.row()
            col = row.column()
            col.template_list(
                "SKYBRUSH_UL_lightfxlist",
                "OBJECT_PT_skybrush_light_effects_panel",
                light_effects,
                "entries",
                light_effects,
                "active_entry_index",
            )

            col = row.column(align=True)
            col.operator(CreateLightEffectOperator.bl_idname, icon="ADD", text="")
            col.operator(RemoveLightEffectOperator.bl_idname, icon="REMOVE", text="")
            col.separator()
            col.operator(
                CreateOrSelectGlobalLightEffectOperator.bl_idname, icon="WORLD", text=""
            )
            col.separator()
            col.operator(DuplicateLightEffectOperator.bl_idname, icon="DUPLICATE", text="")
            col.separator()
            col.operator(MoveLightEffectUpOperator.bl_idname, icon="TRIA_UP", text="")
            col.operator(MoveLightEffectDownOperator.bl_idname, icon="TRIA_DOWN", text="")

        else:
            storyboard = scene.skybrush.storyboard
            section_names = {
                section.name for section in storyboard.entries_or_transitions
            }
            grouped_indices = {
                index
                for index, effect in enumerate(light_effects.entries)
                if effect.storyboard_entry_or_transition_selection in section_names
            }

            page_size = 8
            attached_names = {effect.storyboard_entry_or_transition_selection for effect in light_effects.entries}
            visible = [i for i, section in enumerate(storyboard.entries_or_transitions) if not section.group_removed or section.name in attached_names]
            group_count = len(visible)
            last_page = max(0, (group_count - 1) // page_size)
            page = min(light_effects.group_page, last_page)
            page_start = page * page_size
            page_end = min(page_start + page_size, group_count)

            if group_count > page_size:
                navigation = layout.row(align=True)
                previous = navigation.row(align=True)
                previous.enabled = page > 0
                params = previous.operator(
                    ChangeLightEffectGroupPageOperator.bl_idname,
                    icon="TRIA_LEFT",
                    text="",
                )
                params.step = -1
                navigation.label(text=f"{translate('Storyboard Groups')}  {page + 1} / {last_page + 1}")
                following = navigation.row(align=True)
                following.enabled = page < last_page
                params = following.operator(
                    ChangeLightEffectGroupPageOperator.bl_idname,
                    icon="TRIA_RIGHT",
                    text="",
                )
                params.step = 1

            groups = [(storyboard.entries_or_transitions[i], f"SB_GROUP_{i}", False)
                      for i in visible[page_start:page_end]]
            groups.extend((g, f"LOOSE_{g.name}", True) for g in light_effects.loose_groups)
            for section, list_id, loose in groups:
                indices = [
                    index
                    for index, effect in enumerate(light_effects.entries)
                    if (effect.loose_group if loose else effect.storyboard_entry_or_transition_selection) == section.name
                ]
                box = layout.box()
                header = box.row(align=True)
                header.prop(
                    section,
                    "expanded",
                    text="",
                    emboss=False,
                    icon="TRIA_DOWN" if section.expanded else "TRIA_RIGHT",
                )
                header.label(text=section.display_name or section.name, icon="OUTLINER_COLLECTION", translate=False)
                rename = header.operator(RenameLightGroupOperator.bl_idname, text="", icon="GREASEPENCIL")
                rename.section = section.name
                rename.label = section.display_name or section.name
                if loose:
                    header.operator(BindLightGroupOperator.bl_idname, icon="LINKED").section = section.name
                create = header.operator(
                    CreateLightEffectOperator.bl_idname, icon="ADD", text=""
                )
                create.storyboard_section = section.name

                header.operator(LoadLightFavoriteOperator.bl_idname, text="", icon="SOLO_ON").section = section.name
                header.operator(LoadGroupFavoriteOperator.bl_idname, text="", icon="FILE_FOLDER").section = section.name
                save = header.row(align=True)
                save.enabled = bool(indices)
                save.operator(SaveGroupFavoriteOperator.bl_idname, text="", icon="FILE_TICK").section = section.name
                minus = header.row(align=True)
                minus.enabled = light_effects.active_entry_index in indices
                minus.operator(RemoveLightEffectOperator.bl_idname, text="", icon="REMOVE")
                remove = header.row(align=True)
                remove.enabled = not indices
                remove.operator(RemoveLightGroupOperator.bl_idname, text="", icon="TRASH").section = section.name

                if section.expanded:
                    if indices:
                        box.template_list(
                            "SKYBRUSH_UL_lightfxlist",
                            list_id,
                            light_effects,
                            "entries",
                            light_effects,
                            "active_entry_index",
                            rows=min(4, len(indices)),
                        )
                    else:
                        empty = box.row()
                        empty.enabled = False
                        empty.label(text="No light effects", icon="INFO")

            unattached = [
                index for index in range(len(light_effects.entries))
                if index not in grouped_indices and not light_effects.entries[index].loose_group
            ]
            if unattached:
                box = layout.box()
                header = box.row(align=True)
                header.prop(
                    light_effects,
                    "unattached_expanded",
                    text="",
                    emboss=False,
                    icon=(
                        "TRIA_DOWN"
                        if light_effects.unattached_expanded
                        else "TRIA_RIGHT"
                    ),
                )
                header.label(text="Unattached", icon="UNLINKED")
                minus = header.row(align=True)
                minus.enabled = light_effects.active_entry_index in unattached
                minus.operator(RemoveLightEffectOperator.bl_idname, text="", icon="REMOVE")
                if light_effects.unattached_expanded:
                    box.template_list(
                        "SKYBRUSH_UL_lightfxlist",
                        "SB_UNATTACHED",
                        light_effects,
                        "entries",
                        light_effects,
                        "active_entry_index",
                        rows=min(4, len(unattached)),
                    )

            toolbar = layout.row(align=True)
            toolbar.operator(SyncLightNamesOperator.bl_idname, icon="FILE_REFRESH")
            toolbar.operator(
                CreateOrSelectGlobalLightEffectOperator.bl_idname, icon="WORLD", text=""
            )
            toolbar.operator(DuplicateLightEffectOperator.bl_idname, icon="DUPLICATE", text="")
            toolbar.operator(MoveLightEffectUpOperator.bl_idname, icon="TRIA_UP", text="")
            toolbar.operator(MoveLightEffectDownOperator.bl_idname, icon="TRIA_DOWN", text="")



        #####################################################################

        entry = light_effects.active_entry
        if entry is not None:
            layout.operator(SaveLightFavoriteOperator.bl_idname, icon="SOLO_ON")
            layout.prop(entry, "type")

            if entry.texture:
                if entry.type == "COLOR_RAMP":
                    row = layout.box()
                    row.template_color_ramp(entry.texture, "color_ramp")
                    custom = custom_colors(light_effects)
                    strip = row.row(align=True)
                    strip.use_property_split = False
                    for i, rgb in enumerate([rgb for _, rgb in SWATCHES] + custom):
                        if i:
                            strip.separator(factor=1.5)
                        key = SWATCHES[i][0] if i < 8 else f"custom_{i}"
                        icon = _swatch_icons.get(key) or _swatch_icons.new(key)
                        if i >= 8:
                            icon.icon_size = (16, 16)
                            icon.icon_pixels_float = (*rgb, 1.0) * 256
                        cell = strip.row(align=True)
                        cell.operator(
                            ApplySwatchOperator.bl_idname, text="", emboss=False,
                            icon_value=icon.icon_id,
                        ).index = i
                        if i >= 8:
                            cell.operator(RemoveLightSwatchOperator.bl_idname, text="", icon="X").index = i-8
                    add = strip.row()
                    add.enabled = len(custom) < 10
                    add.operator(AddLightSwatchOperator.bl_idname, text="", icon="ADD")
                elif entry.type == "IMAGE":
                    row = layout.row()

                    col = row.column()
                    col.prop_search(entry.texture, "image", bpy.data, "images", text="")

                    col = row.column(align=True)
                    subrow = col.row(align=True)
                    subrow.operator("image.open", icon="FILE_FOLDER", text="")
                    subrow.operator(
                        InvalidateLightEffectPixelCacheOperator.bl_idname,
                        icon="FILE_REFRESH",
                        text="",
                    )
                elif entry.type == "FUNCTION":
                    row = self.layout.box()
                    row.prop(entry.color_function, "path", text="")
                    row.prop(entry.color_function, "name", text="")
                else:
                    row = layout.box()
                    row.alert = True
                    row.label(
                        text="Invalid light effect type",
                        icon="ERROR",
                    )
                    layout.separator()

            col = layout.column()

            if entry.is_global_transition:
                box = col.box()
                box.label(
                    text=translate(
                        "Automatically fills any part of the timeline not "
                        "covered by another light effect"
                    ),
                    icon="WORLD",
                )
            else:
                # TODO: remove bullet from beginning of text on UI somehow
                story = col.column()
                story.enabled = not entry.use_marker_range
                if light_effects.legacy_list:
                    story.prop_search(
                        entry,
                        "storyboard_entry_or_transition_selection",
                        scene.skybrush.storyboard,
                        "entries_or_transitions",
                        text="Bind Effect Timing to Storyboard Section",
                    )
                else:
                    split = story.split(factor=getattr(story, "property_split_factor", 0.4) or 0.4)
                    label = split.row()
                    label.alignment = "RIGHT"
                    label.label(text="Bind Effect Timing to Storyboard Section")
                    split.menu(
                        LightEffectAttachmentMenu.bl_idname,
                        text=entry.storyboard_entry_or_transition_selection or translate("Attach to"),
                        translate=False,
                    )
                col.prop(entry, "use_marker_range", text="Use Marker Range")
                marker = col.row()
                marker.enabled = entry.use_marker_range
                marker.prop(
                    entry,
                    "marker_mapping",
                    text=translate("Start Marker and End Marker"),
                )
                if entry.storyboard_entry_or_transition_selection and not entry.use_marker_range:
                    row = col.row()
                    row.prop(
                        entry,
                        "frame_start",
                        text=f"{translate('Start Frame')} ({entry.frame_start_offset:+})",
                    )
                    row.separator()
                    row.operator(
                        SetLightEffectStartFrameOperator.bl_idname,
                        icon="TRIA_LEFT",
                        text="",
                    )
                    col.prop(
                        entry,
                        "duration",
                        text=f"{translate('Duration')} ({entry.duration_offset:+})",
                    )
                    row = col.row()
                    row.prop(
                        entry,
                        "frame_end",
                        text=f"{translate('End Frame')} ({entry.frame_end_offset:+})",
                    )
                    row.separator()
                    row.operator(
                        SetLightEffectEndFrameOperator.bl_idname,
                        icon="TRIA_LEFT",
                        text="",
                    )
                else:
                    row = col.row()
                    row.prop(entry, "frame_start")
                    row.separator()
                    row.operator(
                        SetLightEffectStartFrameOperator.bl_idname,
                        icon="TRIA_LEFT",
                        text="",
                    )
                    col.prop(entry, "duration")
                    row = col.row()
                    row.prop(entry, "frame_end")
                    row.separator()
                    row.operator(
                        SetLightEffectEndFrameOperator.bl_idname,
                        icon="TRIA_LEFT",
                        text="",
                    )
            col.separator()
            col.prop(entry, "fade_in_duration")
            col.prop(entry, "fade_out_duration")

            col.separator()
            col.prop(entry, "mesh")

            col.separator()
            if entry.type == "IMAGE":
                col.prop(entry, "image_mapping_source")

            use_axis_mapping = (
                entry.type != "IMAGE" or entry.image_mapping_source == "AXES"
            )
            if (entry.type == "COLOR_RAMP" or entry.type == "IMAGE") and use_axis_mapping:
                col.prop(entry, "output")
                if output_type_is_experimental(entry.output):
                    draw_experimental_feature_warning(col)
                if entry.output in ("CUSTOM", "CUSTOM_V2"):
                    col.prop(entry.output_function, "path", text="Fn file")
                    col.prop(entry.output_function, "name", text="Fn name")
                elif entry.output == "LIGHT_PRESET":
                    col.prop(entry, "preset_id_enum")
            if use_axis_mapping and output_type_supports_mapping_mode(entry.output):
                col.prop(entry, "output_mapping_mode")
            if entry.type == "IMAGE":
                if entry.image_mapping_source == "CAMERA":
                    col.prop(entry, "mapping_camera")
                    hint = col.row()
                    hint.enabled = False
                    hint.label(text="Mesh defines the projected image bounds", icon="INFO")
                else:
                    col.prop(entry, "output_y")
                    if output_type_is_experimental(entry.output_y):
                        draw_experimental_feature_warning(col)
                    if entry.output_y in ("CUSTOM", "CUSTOM_V2"):
                        col.prop(entry.output_function_y, "path", text="Fn file")
                        col.prop(entry.output_function_y, "name", text="Fn name")
                    if output_type_supports_mapping_mode(entry.output_y):
                        col.prop(entry, "output_mapping_mode_y")

            col.prop(entry, "drone_group")
            col.prop(entry, "target")
            col.prop(entry, "invert_target")

            col.separator()
            col.prop(entry, "blend_mode")
            col.prop(entry, "influence", slider=True)

            if effect_type_supports_randomization(entry.type):
                col.prop(entry, "randomness", slider=True)
