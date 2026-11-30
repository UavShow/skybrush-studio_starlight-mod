# Adapted from Batch Emission Strength Plus 1.3.0, by for 海爾.
import bpy

def iter_materials_from_selected_objects(context):
    seen = set()
    for obj in context.selected_objects:
        for slot in getattr(obj, "material_slots", []):
            mat = slot.material
            if mat and mat not in seen:
                seen.add(mat)
                yield mat

def set_or_mul_socket(socket, value, mode, insert_keyframe):
    if socket.is_linked:
        return False, "linked"
    try:
        v = float(value)
        if mode == 'SET':
            socket.default_value = v
        else:
            socket.default_value *= v
        if insert_keyframe:
            socket.keyframe_insert(data_path='default_value')
        return True, None
    except Exception as e:
        return False, str(e)

def find_output_surface_socket(nt):
    # 回傳 (output_node, surface_socket)
    for n in nt.nodes:
        if n.type == 'OUTPUT_MATERIAL':
            return n, n.inputs.get("Surface")
    return None, None

def ensure_emission_chain(mat, override_surface=False):
    """
    確保有 Emission 節點接到 Output Surface。
    若 Surface 已連線，依 override_surface 決定是否拔掉重接。
    回傳 (emission_node, strength_socket, 是否新建)
    """
    nt = mat.node_tree
    out_node, surf_sock = find_output_surface_socket(nt)
    if not out_node or not surf_sock:
        return None, None, False

    # 若已經有 Emission 連在 Surface，就直接使用那顆
    if surf_sock.is_linked:
        from_node = surf_sock.links[0].from_node
        if from_node.type == 'EMISSION':
            return from_node, from_node.inputs.get("Strength"), False
        if not override_surface:
            # 不覆寫就放棄建立，交由上層統計為「linked」
            return None, None, False
        # 需要覆寫：先清掉既有連線
        while surf_sock.is_linked:
            nt.links.remove(surf_sock.links[0])

    # 建立一顆 Emission，接上 Surface
    emis = nt.nodes.new("ShaderNodeEmission")
    emis.location = (out_node.location.x - 220, out_node.location.y)
    # 預設白色方便看
    emis.inputs["Color"].default_value = (1, 1, 1, 1)
    nt.links.new(emis.outputs["Emission"], surf_sock)
    return emis, emis.inputs.get("Strength"), True

def apply_to_material(mat, value, mode, insert_keyframe, auto_build, override_surface):
    """
    先嘗試直接改：
      - Emission Shader 'Strength'
      - Principled BSDF 'Emission Strength'
    都找不到時，若 auto_build=True，則建立 Emission 並改強度。
    回傳統計 dict。
    """
    stats = {"edited": 0, "linked": 0, "not_found": 0, "built": 0, "errors": 0}

    if not mat.use_nodes or not mat.node_tree:
        # 這類材質沒有節點樹；若允許就建樹
        mat.use_nodes = True

    nt = mat.node_tree
    nodes = nt.nodes
    touched = False

    # 1) Emission 節點
    for n in [n for n in nodes if n.type == 'EMISSION']:
        sock = n.inputs.get("Strength")
        if sock:
            ok, reason = set_or_mul_socket(sock, value, mode, insert_keyframe)
            if ok:
                stats["edited"] += 1; touched = True
            elif reason == "linked":
                stats["linked"] += 1
            else:
                stats["errors"] += 1

    # 2) Principled Emission Strength
    for n in [n for n in nodes if n.type == 'BSDF_PRINCIPLED']:
        sock = n.inputs.get("Emission Strength")
        if sock:
            ok, reason = set_or_mul_socket(sock, value, mode, insert_keyframe)
            if ok:
                stats["edited"] += 1; touched = True
            elif reason == "linked":
                stats["linked"] += 1
            else:
                stats["errors"] += 1

    # 3) 都沒改到 → 視需求建立 Emission
    if not touched:
        if auto_build:
            emis, strength_sock, built = ensure_emission_chain(mat, override_surface)
            if emis and strength_sock:
                stats["built"] += 1 if built else 0
                ok, reason = set_or_mul_socket(strength_sock, value, 'SET' if mode=='SET' else 'MUL', insert_keyframe)
                if ok:
                    stats["edited"] += 1
                elif reason == "linked":
                    stats["linked"] += 1
                else:
                    stats["errors"] += 1
            else:
                # 可能是 Output Surface 被連線且不允許覆寫
                stats["linked"] += 1
        else:
            stats["not_found"] += 1

    return stats


def has_output_bloom(tree):
    """Recognize an existing Bloom on the active group output's image path."""
    output = next((node for node in tree.nodes
                   if node.type == 'GROUP_OUTPUT' and node.is_active_output), None)
    if output is None:
        return False
    image = next((socket for socket in output.inputs if socket.type == 'RGBA'), None)
    pending = [link.from_node for link in image.links] if image else []
    visited = set()
    while pending:
        node = pending.pop()
        if node in visited:
            continue
        visited.add(node)
        if (node.bl_idname == 'CompositorNodeGlare' and not node.mute
                and node.inputs['Type'].default_value == 'Bloom'):
            return True
        for socket in node.inputs:
            if socket.type == 'RGBA' or node.type == 'REROUTE':
                pending.extend(link.from_node for link in socket.links)
    return False


def ensure_scene_bloom(context):
    effects = context.scene.compositor_effects
    for effect in effects:
        if effect.node_group and has_output_bloom(effect.node_group):
            effect.enable_for_preview = effect.enable_for_render = True
            break
    else:
        tree = bpy.data.node_groups.new("Skybrush Bloom", 'CompositorNodeTree')
        try:
            for direction in ('INPUT', 'OUTPUT'):
                tree.interface.new_socket(name="Image", in_out=direction,
                                          socket_type='NodeSocketColor')
            source = tree.nodes.new('NodeGroupInput')
            glow = tree.nodes.new('CompositorNodeGlare')
            glow.inputs['Type'].default_value = 'Bloom'
            glow.label = "Bloom"
            output = tree.nodes.new('NodeGroupOutput')
            source.location.x, output.location.x = -240, 240
            tree.links.new(source.outputs['Image'], glow.inputs['Image'])
            tree.links.new(glow.outputs['Image'], output.inputs['Image'])
            effect = effects.new("Skybrush Bloom")
            try:
                effect.node_group = tree
            except Exception:
                effects.remove(effect)
                raise
        except Exception:
            bpy.data.node_groups.remove(tree)
            raise
    for area in context.screen.areas if context.screen else ():
        if area.type == 'VIEW_3D':
            area.spaces.active.shading.use_compositor = 'ALWAYS'


# ---------------- UI / Operator ----------------

class SKYBRUSH_PT_batch_emission(bpy.types.Panel):
    bl_label = "Batch Emission Strength"
    bl_idname = "SKYBRUSH_PT_batch_emission"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'LEDs'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        s = context.scene
        col = self.layout.column(align=True)
        col.prop(s, "skybrush_bmes_mode", text="Strength Mode")
        if s.skybrush_bmes_mode == 'SET':
            col.prop(s, "skybrush_bmes_value", text="Target Strength")
        else:
            col.prop(s, "skybrush_bmes_multiplier", text="Multiply Strength")
        col.prop(s, "skybrush_bmes_keyframe", text="Keyframe Strength")

        col.separator()
        col.label(text="When no strength can be edited")
        col.prop(s, "skybrush_bmes_auto_build", text="Create and connect an emission shader")
        col.prop(s, "skybrush_bmes_override_surface", text="Replace existing surface connection")

        col.operator("skybrush.batch_emission_strength", icon='LIGHT')


class SKYBRUSH_OT_batch_emission(bpy.types.Operator):
    bl_idname = "skybrush.batch_emission_strength"
    bl_label = "Apply to Selected Objects"
    bl_description = "Adjust emission strength on selected materials"

    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = context.scene
        mode = s.skybrush_bmes_mode
        val  = s.skybrush_bmes_value if mode == 'SET' else s.skybrush_bmes_multiplier
        insert_kf = s.skybrush_bmes_keyframe
        auto_build = s.skybrush_bmes_auto_build
        override_surface = s.skybrush_bmes_override_surface

        total_mats = 0
        edited = linked = not_found = built = errors = 0

        for mat in iter_materials_from_selected_objects(context):
            total_mats += 1
            st = apply_to_material(
                mat, val, mode, insert_kf, auto_build, override_surface
            )
            edited += st["edited"]
            linked += st["linked"]
            not_found += st["not_found"]
            built += st["built"]
            errors += st["errors"]

        if edited and hasattr(s, "compositor_effects"):
            ensure_scene_bloom(context)

        msg = bpy.app.translations.pgettext_iface('Materials {total_mats} | Edited {edited} | Created {built} | Linked/skipped {linked} | Missing {not_found} | Errors {errors}').format(**locals())
        self.report({'INFO'}, msg)
        return {'FINISHED'}


classes = (SKYBRUSH_OT_batch_emission,)

translations = {
    'Batch Emission Strength': ('批量自发光强度', '放射強度の一括編集'),
    'Strength Mode': ('强度模式', '強度モード'),
    'Target Strength': ('目标强度', '設定する強度'),
    'Multiply Strength': ('强度乘倍', '強度を乗算'),
    'Keyframe Strength': ('插入强度关键帧', '強度にキーフレームを挿入'),
    'When no strength can be edited': ('无可编辑强度时', '編集できる強度がない場合'),
    'Create and connect an emission shader': ('创建自发光节点并连接到表面', '放射シェーダーを作成してサーフェスに接続'),
    'Replace existing surface connection': ('替换已有表面连接', '既存のサーフェス接続を置換'),
    'Apply to Selected Objects': ('应用到选中物体', '選択オブジェクトに適用'),
    'Adjust emission strength on selected materials': ('调整选中物体的材质自发光强度', '選択オブジェクトのマテリアルの放射強度を調整'),
    'Set Strength': ('设定强度', '強度を設定'),
    'Strength Multiplier': ('强度倍率', '強度の倍率'),
    'Set strength to this value': ('将强度设为此值', '強度をこの値に設定'),
    'Multiply the current strength': ('将当前强度乘以倍率', '現在の強度に倍率を掛ける'),
    'Materials {total_mats} | Edited {edited} | Created {built} | Linked/skipped {linked} | Missing {not_found} | Errors {errors}': ('材质 {total_mats} | 修改 {edited} | 新建 {built} | 连接或跳过 {linked} | 未找到 {not_found} | 错误 {errors}', 'マテリアル {total_mats} | 変更 {edited} | 作成 {built} | 接続済み等 {linked} | 未検出 {not_found} | エラー {errors}'),
}

def register():
    catalog = {}
    for locale, index in (("zh_HANS", 0), ("zh_CN", 0), ("ja_JP", 1)):
        catalog[locale] = {(ctx, key): values[index] for key, values in translations.items()
                           for ctx in ("*", "Operator")}
    bpy.app.translations.register(__name__, catalog)
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.skybrush_bmes_mode = bpy.props.EnumProperty(
        name="Strength Mode",
        items=[('SET', "Set Strength", "Set strength to this value"),
               ('MUL', "Multiply Strength", "Multiply the current strength")],
        default='SET'
    )
    bpy.types.Scene.skybrush_bmes_value = bpy.props.FloatProperty(
        name="Target Strength", default=8.0, min=0.0, soft_max=5000.0
    )
    bpy.types.Scene.skybrush_bmes_multiplier = bpy.props.FloatProperty(
        name="Strength Multiplier", default=1.2, min=0.0, soft_max=10.0
    )
    bpy.types.Scene.skybrush_bmes_keyframe = bpy.props.BoolProperty(
        name="Keyframe Strength", default=False
    )
    bpy.types.Scene.skybrush_bmes_auto_build = bpy.props.BoolProperty(
        name="Create and connect an emission shader", default=True
    )
    bpy.types.Scene.skybrush_bmes_override_surface = bpy.props.BoolProperty(
        name="Replace existing surface connection", default=False
    )

def unregister():
    bpy.app.translations.unregister(__name__)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
    del bpy.types.Scene.skybrush_bmes_mode
    del bpy.types.Scene.skybrush_bmes_value
    del bpy.types.Scene.skybrush_bmes_multiplier
    del bpy.types.Scene.skybrush_bmes_keyframe
    del bpy.types.Scene.skybrush_bmes_auto_build
    del bpy.types.Scene.skybrush_bmes_override_surface

