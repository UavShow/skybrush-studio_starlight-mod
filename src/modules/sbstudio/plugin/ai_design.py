"""Local formation design from declarative model responses."""
import base64
import json
import os
import mimetypes
import tempfile
import shutil
import math
import queue
import time
import threading
import urllib.request
from pathlib import Path

import bpy
from bpy.app.translations import pgettext_iface as iface
import numpy as np
from bpy.props import CollectionProperty, BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
from bpy_extras.io_utils import ImportHelper
from mathutils import Matrix
from .model.formation import create_formation

LIBRARY = Path(__file__).with_name("ai_assets") / "glyphs.json"
LIMITS = ("count", "dimension", "spacing", "xy_speed", "z_speed", "speed", "accel", "seconds", "rig")
_jobs = {}


def user_library():
    return Path(bpy.utils.user_resource("DATAFILES", path="starlight/ai-assets", create=True)) / "glyphs.json"


def strokes(value):
    if not isinstance(value, list) or not 1 <= len(value) <= 128:
        raise ValueError("Each pattern requires 1 to 128 strokes")
    result = []
    for line in value:
        a = np.asarray(line, dtype=float)
        if a.ndim != 2 or not 2 <= len(a) <= 512 or a.shape[1] not in (2, 3) or not np.isfinite(a).all() or np.abs(a).max() > 10000:
            raise ValueError("Stroke coordinates must be finite 2D or 3D points")
        # Input axes: horizontal, vertical, optional depth.
        if a.shape[1] == 2:
            a = np.column_stack((a, np.zeros(len(a))))
        result.append(a[:, [0, 2, 1]])
    return result


def library():
    assets = json.loads(LIBRARY.read_text())
    path = user_library()
    if path.exists():
        assets.update(json.loads(path.read_text()))
    return assets


def reference_directory():
    return user_library().parent / "references"


def reference_names(self, context, edit_text):
    root = reference_directory()
    return sorted(p.name for p in root.iterdir() if p.is_file()) if root.exists() else []


def store_reference(source):
    root = reference_directory()
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=root.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        shutil.copyfile(source, temp)
        name = source.name
        index = 1
        while True:
            try:
                os.link(temp, root / name)
                return name
            except FileExistsError:
                index += 1
                name = f"{source.stem} ({index}){source.suffix}"
    finally:
        temp.unlink(missing_ok=True)


def reference_part(name):
    if Path(name).name != name:
        raise ValueError("Select a file from the library")
    source = reference_directory() / name
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    if source.suffix.lower() in bpy.path.extensions_image:
        # Use Blender's image loader, as in DroneMax reference image import.
        image = bpy.data.images.load(str(source), check_existing=False)
        try:
            w, h = image.size
            if max(w, h) > 2048:
                ratio = 2048 / max(w, h)
                image.scale(max(1, round(w * ratio)), max(1, round(h * ratio)))
            with tempfile.TemporaryDirectory() as tmp:
                image.filepath_raw = str(Path(tmp) / "reference.png")
                image.file_format = 'PNG'
                image.save()
                raw = Path(image.filepath_raw).read_bytes()
        finally:
            bpy.data.images.remove(image)
        url = "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
        return {"type": "image_url", "image_url": {"url": url}}
    if source.stat().st_size > 20 * 1024 * 1024:
        raise ValueError("Reference file exceeds 20 MiB. Select a smaller copy.")
    raw = source.read_bytes()
    try:
        content = raw.decode("utf-8-sig")
        if "\x00" not in content:
            return {"type": "text", "text": name + "\n" + content}
    except UnicodeDecodeError:
        pass
    data = "data:" + mime + ";base64," + base64.b64encode(raw).decode("ascii")
    return {"type": "file", "file": {"filename": name, "file_data": data}}


_model_ids = []
_model_status = ""
_model_request = None


def model_names(self, context, edit_text):
    return _model_ids.copy() or json.loads(self.ai_model_cache or "[]")


def refresh_models(prefs, context):
    global _model_status, _model_request
    if _model_request and bpy.app.timers.is_registered(_model_request):
        bpy.app.timers.unregister(_model_request)
    _model_request = None
    _model_ids.clear()
    prefs.ai_model_cache = ""
    _model_status = ""
    url = prefs.ai_endpoint.strip().rstrip("/")
    key = prefs.ai_key.strip()
    if not url.startswith(("https://", "http://localhost:", "http://127.0.0.1:")):
        _model_status = "Enter an HTTPS or localhost API URL"
        return
    result = queue.Queue()

    def fetch():
        try:
            req = urllib.request.Request(url + "/models")
            if key:
                req.add_unredirected_header("Authorization", "Bearer " + key)
            with urllib.request.urlopen(req, timeout=15) as reply:
                models = json.load(reply)["data"]
            result.put((sorted({m["id"] for m in models if isinstance(m.get("id"), str)}), ""))
        except Exception as exc:
            result.put(([], str(exc)))

    def finish():
        global _model_request, _model_status
        if result.empty():
            return 0.15
        models, error = result.get()
        _model_ids.extend(models)
        prefs.ai_model_cache = json.dumps(models)
        _model_status = (iface("Could not fetch models. Enter a model name manually · {}").format(error)
                         if error else iface("Fetched {} models").format(len(models)))
        _model_request = None
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                area.tag_redraw()
        return None

    _model_status = "Fetching models…"
    _model_request = finish
    bpy.app.timers.register(finish, persistent=True)
    threading.Thread(target=fetch, daemon=True).start()


class RefreshModels(bpy.types.Operator):
    bl_idname = "skybrush.ai_refresh_models"
    bl_label = "Refresh model list"

    def execute(self, context):
        refresh_models(context.preferences.addons["ui_skybrush_studio"].preferences, context)
        return {'FINISHED'}


def typed_prompt(self, context):
    if self.prompt.endswith("\n") and self.prompt.strip() and context.scene.session_uid not in _jobs:
        bpy.ops.skybrush.ai_generate()


def pack_path():
    return user_library().with_name("design-pack.json")


class LoadPack(bpy.types.Operator, ImportHelper):
    bl_idname = "skybrush.ai_load_pack"
    bl_label = "Load design data pack"
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={'HIDDEN'})

    def execute(self, context):
        try:
            data = json.loads(Path(self.filepath).read_text(encoding="utf-8-sig"))
            if data.get("version") != 1 or not isinstance(data.get("examples"), list):
                raise ValueError("Expected version=1 and an examples array")
            content = json.dumps(data, ensure_ascii=False)
            if len(content) > 100000:
                raise ValueError("Data pack exceeds 100,000 characters")
            dest = pack_path()
            temp = dest.with_suffix(".tmp")
            temp.write_text(content, encoding="utf-8")
            temp.replace(dest)
        except (AttributeError, OSError, ValueError) as exc:
            self.report({'ERROR'}, iface(str(exc)))
            return {'CANCELLED'}
        self.report({'INFO'}, iface("Loaded {} design examples").format(len(data['examples'])))
        return {'FINISHED'}


def font_lines(text, settings):
    curve = bpy.data.curves.new("AI lettering", 'FONT')
    obj = bpy.data.objects.new("AI lettering", curve)
    try:
        bpy.context.scene.collection.objects.link(obj)
        curve.body = text
        curve.font = bpy.data.fonts.load(bpy.path.abspath(settings.font_path), check_existing=True)
        curve.size = settings.font_size
        curve.space_character = settings.font_spacing
        curve.align_x = settings.font_align
        curve.fill_mode = 'NONE'
        bpy.context.view_layer.update()
        evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        mesh = evaluated.to_mesh()
        neighbors = {}
        for edge in mesh.edges:
            a, b = edge.vertices
            neighbors.setdefault(a, set()).add(b)
            neighbors.setdefault(b, set()).add(a)
        contours = []
        while neighbors:
            idx = next(iter(neighbors))
            line = []
            while True:
                v = mesh.vertices[idx].co
                line.append((v.x, 0, v.y))
                if idx not in neighbors:
                    break
                nxt = neighbors[idx].pop()
                neighbors[nxt].remove(idx)
                for key in (idx, nxt):
                    if not neighbors[key]:
                        del neighbors[key]
                idx = nxt
            contours.append(np.asarray(line))
        evaluated.to_mesh_clear()
        if not contours:
            raise ValueError("Font has no usable outlines")
        return contours
    finally:
        bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.curves.remove(curve)


from functools import lru_cache


@lru_cache(maxsize=1)
def installed_fonts():
    roots = [Path(p).expanduser() for p in ("/Library/Fonts", "/System/Library/Fonts", "~/Library/Fonts",
             "/usr/share/fonts", "/usr/local/share/fonts", "~/.local/share/fonts", "~/.fonts")]
    if os.name == "nt":
        roots.extend([Path(os.environ.get("WINDIR","C:/Windows")) / "Fonts",
                      Path(os.environ.get("LOCALAPPDATA","")) / "Microsoft/Windows/Fonts"])
    return sorted({str(f) for root in roots if root.is_dir() for f in root.rglob("*")
                   if f.suffix.lower() in {".otf",".ttf",".ttc"}}, key=lambda path: Path(path).stem.casefold())


def font_search(self, context, edit_text):
    return [p for p in installed_fonts() if edit_text.casefold() in p.casefold() or edit_text == self.font_choice]


def select_font(self, context):
    if self.font_choice in installed_fonts():
        self.font_path = self.font_choice


class ReferencePhoto(bpy.types.PropertyGroup):
    pass


class AddPhotos(bpy.types.Operator, ImportHelper):
    bl_idname = "skybrush.ai_add_photos"
    bl_label = "Add reference images"
    files: CollectionProperty(type=bpy.types.OperatorFileListElement, options={'HIDDEN','SKIP_SAVE'})
    directory: StringProperty(subtype='DIR_PATH')
    filter_glob: StringProperty(default=";".join("*" + ext for ext in sorted(bpy.path.extensions_image)), options={'HIDDEN'})

    def execute(self, context):
        paths = [Path(self.directory) / item.name for item in self.files] or [Path(self.filepath)]
        photos = context.scene.starlight_ai.photos
        for path in paths:
            try:
                if path.suffix.lower() not in bpy.path.extensions_image or not path.is_file():
                    raise ValueError(iface("Could not add image {}").format(path.name))
                name = store_reference(path)
            except (OSError, ValueError) as exc:
                self.report({'WARNING'}, iface(str(exc)))
                continue
            photos.add().name = name
        return {'FINISHED'}


class RemovePhoto(bpy.types.Operator):
    bl_idname = "skybrush.ai_remove_photo"
    bl_label = "Remove reference image"
    index: IntProperty()

    def execute(self, context):
        photos = context.scene.starlight_ai.photos
        if 0 <= self.index < len(photos):
            photos.remove(self.index)
        return {'FINISHED'}


class AISettings(bpy.types.PropertyGroup):
    count: IntProperty(name="Drone count", default=64, min=2, max=1000)
    dimension: EnumProperty(name="Formation dimension", items=[(x,x,"") for x in ("2D","2.5D","3D")])
    spacing: FloatProperty(name="Minimum spacing (m)", default=2, min=0.1)
    xy_speed: FloatProperty(name="XY speed limit (m/s)", default=4.5, min=0.01)
    z_speed: FloatProperty(name="Z speed limit (m/s)", default=2, min=0.01)
    speed: FloatProperty(name="Total speed limit (m/s)", default=5, min=0.01)
    accel: FloatProperty(name="Acceleration limit (m/s²)", default=3, min=0.01)
    seconds: FloatProperty(name="Segment duration (s)", default=10, min=0.2, max=600)
    rig: BoolProperty(name="Generate editable armature")
    prompt: StringProperty(name="Describe your design", options={'TEXTEDIT_UPDATE'}, update=typed_prompt)
    transcript: StringProperty(name="Chat history")
    max_x: FloatProperty(name="Maximum X length (m), 0 for unlimited", min=0)
    max_y: FloatProperty(name="Maximum Y width (m), 0 for unlimited", min=0)
    max_z: FloatProperty(name="Maximum Z height (m), 0 for unlimited", min=0)
    height: FloatProperty(name="Pattern center altitude (m)", default=100)
    font_path: StringProperty(name="Upload custom font", subtype='FILE_PATH')
    font_choice: StringProperty(name="Select font", search=font_search, update=select_font)
    font_size: FloatProperty(name="Font size (m)", default=30, min=0.1)
    font_spacing: FloatProperty(name="Character spacing", default=7.5, min=0.1)
    font_align: EnumProperty(name="Text alignment", default="CENTER", items=[('LEFT','Align left',''),('CENTER','Align center',''),('RIGHT','Align right','')])
    photos: CollectionProperty(type=ReferencePhoto)
    reference: StringProperty(name="Reference asset", search=reference_names)
    output: EnumProperty(name="Output geometry", items=[
        ("EMPTY", "Empty · Plain Axes", ""), ("WIRE", "Vertices and edges", "")])
    draft: StringProperty()
    history: StringProperty(default="[]")
    status: StringProperty()


class ImportAssets(bpy.types.Operator, ImportHelper):
    bl_idname = "skybrush.ai_import_assets"
    bl_label = "Import glyphs and patterns"
    filename_ext = ""

    def execute(self, context):
        try:
            source = Path(self.filepath)
            data = None
            if source.suffix.lower() == ".json":
                try:
                    candidate = json.loads(source.read_text(encoding="utf-8-sig"))
                    if isinstance(candidate, dict) and candidate:
                        for name, lines in candidate.items():
                            if not name.strip():
                                raise ValueError("Asset needs a name")
                            strokes(lines)
                        data = candidate
                except (ValueError, TypeError):
                    pass
            if data is None:
                name = store_reference(source)
                context.scene.starlight_ai.reference = name
                self.report({'INFO'}, iface("Imported and selected {}").format(name))
                return {'FINISHED'}
            path = user_library()
            saved = json.loads(path.read_text()) if path.exists() else {}
            saved.update(data)
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
            temp.replace(path)
        except (ValueError, TypeError, OSError) as exc:
            self.report({'ERROR'}, iface(str(exc)))
            return {'CANCELLED'}
        self.report({'INFO'}, iface("Imported {} assets").format(len(data)))
        return {'FINISHED'}


def geometry(plan, settings, *, with_edges=False):
    assets = library()
    names = plan.get("assets", [])
    if not isinstance(names, list) or len(names) > 32:
        raise ValueError("Invalid asset sequence")
    lines = []
    offset = 0
    use_font = bool(settings.font_path and plan.get("text"))
    for name in ([] if use_font else names):
        if name not in assets:
            raise ValueError(iface("Missing asset {}").format(name))
        glyph = strokes(assets[name])
        pts = np.vstack(glyph)
        size = max(np.ptp(pts, axis=0).max(), 1e-8)
        for line in glyph:
            lines.append((line - pts.min(axis=0)) / size + [offset, 0, 0])
        offset += np.ptp(pts[:,0]) / size + 0.25
    if use_font:
        lines = font_lines(plan["text"], settings)
    elif not names:
        lines = strokes(plan.get("strokes"))
    lengths = [np.linalg.norm(np.diff(line, axis=0), axis=1) for line in lines]
    total = sum(x.sum() for x in lengths)
    if total <= 0:
        raise ValueError("Asset strokes have zero length")
    candidates = []
    stroke_ends = []
    for line, distances in zip(lines, lengths):
        for start, end, length in zip(line, line[1:], distances):
            if length:
                steps = max(2, math.ceil(settings.count * 8 * length / total))
                candidates.extend(np.linspace(start, end, steps))
        stroke_ends.append(len(candidates))
    points = np.asarray(candidates)
    if settings.dimension == "2D":
        points[:,1] = 0
    elif settings.dimension == "2.5D":
        depth = np.ptp(points[:,1])
        if depth:
            points[:,1] *= min(1, max(np.ptp(points[:,0]), np.ptp(points[:,2])) * 0.2 / depth)
    points, inverse = np.unique(points, axis=0, return_inverse=True)
    # Farthest-point sampling also gives the minimum separation on the last pick.
    indices = [0]
    distances = np.full(len(points), np.inf)
    for _ in range(1, settings.count):
        distances = np.minimum(distances, np.linalg.norm(points-points[indices[-1]], axis=1))
        index = int(distances.argmax())
        gap = distances[index]
        if gap < 1e-8:
            raise ValueError("Too few usable points. Select another asset.")
        indices.append(index)
    scale = settings.spacing * 1.0001 / gap
    if use_font and scale > 1.001:
        raise ValueError("Increase the font size or reduce the point count to meet minimum spacing")
    pts = points[indices] * (1 if use_font else scale)
    for span, limit in zip(np.ptp(pts, axis=0), (settings.max_x, settings.max_y, settings.max_z)):
        if limit and span > limit + 1e-6:
            raise ValueError("Pattern exceeds size limits. Adjust dimensions, point count or spacing.")
    pts -= (pts.max(axis=0) + pts.min(axis=0)) / 2
    if with_edges:
        lookup = {idx: i for i, idx in enumerate(indices)}
        edges = set()
        start = 0
        for end in stroke_ends:
            previous = None
            for idx in inverse[start:end].ravel():
                if idx in lookup:
                    current = lookup[idx]
                    if previous is not None and previous != current:
                        edges.add(tuple(sorted((previous, current))))
                    previous = current
            start = end
        return pts, sorted(edges)
    return pts


def motion(plan, settings, duration):
    delta = np.asarray(plan.get("move", [0,0,0]), dtype=float)
    if delta.shape != (3,) or not np.isfinite(delta).all() or np.abs(delta).max() > 10000:
        raise ValueError("Invalid translation animation parameters")
    # Cubic smoothstep on [0,T]: max speed 1.5/T, max acceleration 6/T².
    dist = np.linalg.norm(delta)
    ratio = max(1, 1.5*np.linalg.norm(delta[:2])/(duration*settings.xy_speed),
                1.5*abs(delta[2])/(duration*settings.z_speed),
                1.5*dist/(duration*settings.speed), 6*dist/(duration**2*settings.accel))
    return delta / ratio


def request_plan(url, key, model, messages, responses, db_url="", db_key=""):
    try:
        if db_url:
            try:
                if not db_url.startswith(("https://", "http://localhost:", "http://127.0.0.1:")):
                    raise ValueError("Invalid lettering algorithm URL")
                content = messages[-1]["content"]
                query = json.loads(content if isinstance(content, str) else content[0]["text"])
                data = {"query": query["prompt"], "constraints": query["constraints"]}
                if isinstance(content, list):
                    images = [part["image_url"]["url"] for part in content if part["type"] == "image_url"]
                    if images:
                        data["reference_images"] = images
                req = urllib.request.Request(db_url, data=json.dumps(data).encode(), headers={"Content-Type":"application/json"})
                if db_key:
                    req.add_unredirected_header("Authorization", "Bearer " + db_key)
                with urllib.request.urlopen(req, timeout=20) as reply:
                    result = json.loads(reply.read(2000000))
                design = result.get("design", result)
                if result.get("solved", True) and isinstance(design, dict) and isinstance(design.get("name"), str):
                    strokes(design.get("strokes"))
                    responses.put(({"name": design["name"], "strokes": design["strokes"], "move": design.get("move", [0,0,0])}, ""))
                    return
            except (OSError, ValueError, TypeError, AttributeError):
                pass
        if not model.strip() or not url.startswith(("https://", "http://localhost:", "http://127.0.0.1:")):
            raise ValueError("Lettering solver found no solution. Configure a fallback model.")
        body = json.dumps(dict(model=model, messages=messages)).encode()
        req = urllib.request.Request(url, data=body, headers={
            "Content-Type":"application/json"})
        if key:
            req.add_unredirected_header("Authorization", "Bearer " + key)
        with urllib.request.urlopen(req, timeout=60) as reply:
            body = reply.read(2_000_000)
        content = json.loads(body)["choices"][0]["message"]["content"].strip()
        if content.startswith("```"):
            content = content.split("\n",1)[1].rsplit("```",1)[0]
        plan = json.loads(content)
        if not isinstance(plan, dict) or not isinstance(plan.get("name"), str):
            raise ValueError("Response is missing a design name")
        responses.put((plan, ""))
    except Exception as exc:
        responses.put((None, str(exc)))


class Generate(bpy.types.Operator):
    bl_idname = "skybrush.ai_generate"
    bl_label = "Generate design"

    def execute(self, context):
        scene = context.scene
        settings = scene.starlight_ai
        addon = context.preferences.addons.get("ui_skybrush_studio")
        if addon is None:
            self.report({'ERROR'}, "Enable Starlight and configure the model API in Preferences")
            return {'CANCELLED'}
        prefs = addon.preferences
        url = prefs.ai_endpoint.strip().rstrip("/")
        if not settings.prompt.strip():
            self.report({'ERROR'}, "Enter the API URL, model name and design description")
            return {'CANCELLED'}
        token = scene.session_uid
        if token in _jobs:
            return {'CANCELLED'}
        started = time.monotonic()
        prompt = settings.prompt.strip()
        system = ("Design a drone formation. Reply only with JSON fields name, assets "
                  "(ordered list of exact library names, preferred for lettering), strokes "
                  "(fallback polylines of [horizontal,vertical,depth] points), move "
                  "(world XYZ translation in metres). For lettering also return text containing the exact literal lettering and line breaks. Only translation is supported. "
                  "Use the client's constraints and previous design when revising.")
        payload = dict(prompt=prompt, library=list(library()), previous=settings.draft,
                       constraints={k:getattr(settings,k) for k in (*LIMITS,"height","max_x","max_y","max_z","font_size","font_spacing","font_align")})
        payload["constraints"]["font"] = Path(settings.font_path).name
        payload["conversation"] = json.loads(settings.history)[-8:]
        if pack_path().exists():
            payload["examples"] = json.loads(pack_path().read_text())["examples"]
        messages = [dict(role="system",content=system),dict(role="user",content=json.dumps(payload,ensure_ascii=False))]
        names = [name for name in [settings.reference, *(photo.name for photo in settings.photos)] if name]
        if names:
            parts = [{"type": "text", "text": messages[-1]["content"]}]
            for name in dict.fromkeys(names):
                try:
                    parts.append(reference_part(name))
                except (RuntimeError, ValueError, OSError) as exc:
                    self.report({'ERROR'}, f"{name} · {exc}")
                    return {'CANCELLED'}
            messages[-1]["content"] = parts
        responses = queue.Queue()
        def finish():
            if responses.empty():
                return 0.2
            _jobs.pop(token, None)
            current = next((s for s in bpy.data.scenes if s.session_uid == token), None)
            if current:
                target = current.starlight_ai
                plan, error = responses.get()
                try:
                    if error:
                        raise ValueError(error)
                    motion(plan, target, target.seconds)
                    target.draft = json.dumps(plan,ensure_ascii=False)
                    history = json.loads(target.history)
                    history.append([prompt, plan["name"]])
                    target.history = json.dumps(history,ensure_ascii=False)
                    window = next((w for w in bpy.context.window_manager.windows if w.scene == current), None)
                    if window is None:
                        raise ValueError("Switch back to the original scene and generate again")
                    with bpy.context.temp_override(window=window):
                        if bpy.ops.skybrush.ai_apply() != {'FINISHED'}:
                            raise ValueError("Could not create the design")
                    target.status += " · " + iface("Elapsed {:.1f} s").format(time.monotonic()-started)
                except (RuntimeError, OSError, TypeError, ValueError, KeyError) as exc:
                    target.status = iface(str(exc))
                target.transcript += f"\n{iface('AI Assistant')} · " + target.status + "\n"
                for window in bpy.context.window_manager.windows:
                    for area in window.screen.areas:
                        if area.type == 'VIEW_3D':
                            area.tag_redraw()
            return None
        _jobs[token] = finish
        settings.status = "Generating design…"
        settings.transcript += f"\n{iface('You')} · " + prompt + "\n"
        settings.prompt = ""
        bpy.app.timers.register(finish, persistent=True)
        threading.Thread(target=request_plan,args=(url+"/chat/completions",prefs.ai_key,
                         prefs.ai_model,messages,responses,prefs.ai_database_url.strip(),prefs.ai_database_key),daemon=True).start()
        return {'FINISHED'}


class Apply(bpy.types.Operator):
    bl_idname = "skybrush.ai_apply"
    bl_label = "Append to storyboard"
    bl_options = {'REGISTER','UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and bool(context.scene.starlight_ai.draft)

    def execute(self, context):
        scene = context.scene
        settings = scene.starlight_ai
        fps = scene.render.fps / scene.render.fps_base
        frames = max(2, round(settings.seconds * fps))
        try:
            plan = json.loads(settings.draft)
            pts, edges = geometry(plan, settings, with_edges=True)
            delta = motion(plan, settings, (frames-1)/fps)
        except (ValueError, KeyError, TypeError) as exc:
            self.report({'ERROR'}, iface(str(exc)))
            return {'CANCELLED'}

        wire = settings.output == 'WIRE'
        formation = create_formation(plan["name"] or "AI", None if wire else pts.tolist(), generated=True)
        if not any(collection == formation for collection in scene.collection.children_recursive):
            scene.collection.children.link(formation)
        if wire:
            mesh = bpy.data.meshes.new(formation.name)
            mesh.from_pydata(pts.tolist(), edges, [])
            mesh.update()
            obj = bpy.data.objects.new(formation.name, mesh)
            formation.objects.link(obj)
            markers = obj.vertex_groups.new(name="Markers")
            markers.add(list(range(len(pts))), 1.0, 'REPLACE')
            obj.skybrush.formation_vertex_group = markers.name
        else:
            for marker in formation.objects:
                marker.empty_display_type = 'PLAIN_AXES'
                marker.empty_display_size *= 1.5
        story = scene.skybrush.storyboard
        entry = story.add_new_entry(formation=formation, duration=frames, select=True, context=context)
        arm = bpy.data.armatures.new(formation.name) if settings.rig else None
        root = bpy.data.objects.new(formation.name+" · Motion",arm)
        controllers = next((c for c in scene.collection.children if c.get("ai_controllers")), None)
        if controllers is None:
            controllers = bpy.data.collections.new("Ai设计 · 父级控制器")
            controllers["ai_controllers"] = True
            scene.collection.children.link(controllers)
        controllers.objects.link(root)
        root.location.z = settings.height
        if not arm:
            root.empty_display_size *= 5
        # Keep the controller out of the formation marker count.
        if arm:
            context.view_layer.objects.active = root
            root.select_set(True)
            bpy.ops.object.mode_set(mode='EDIT')
            bone = arm.edit_bones.new("Formation")
            bone.head, bone.tail = (0,0,0),(0,0,1)
            bpy.ops.object.mode_set(mode='OBJECT')
        for marker in formation.objects:
            marker.parent = root
            if arm:
                marker.parent_type = 'BONE'
                marker.parent_bone = "Formation"
                pose = root.pose.bones["Formation"]
                marker.matrix_parent_inverse = (pose.matrix @ Matrix.Translation((0, pose.length, 0))).inverted()
        first = entry.frame_start
        last = first + frames - 1
        if np.any(delta):
            root.keyframe_insert(data_path="location", frame=first)
            root.location = (delta + [0, 0, settings.height]).tolist()
            root.keyframe_insert(data_path="location", frame=last)
            anim = root.animation_data
            bag = anim.action.layers[0].strips[0].channelbag(anim.action_slot)
            for curve in bag.fcurves:
                a,b = curve.keyframe_points
                a.interpolation = 'BEZIER'
                a.handle_right_type = b.handle_left_type = 'FREE'
                a.handle_right = (first+(last-first)/3, a.co.y)
                b.handle_left = (last-(last-first)/3, b.co.y)
                curve.update()
        scene.frame_set(first)
        settings.status = iface("Added {} · {} drones").format(formation.name, len(pts))
        return {'FINISHED'}


class MigrateChat(bpy.types.Operator):
    bl_idname = "skybrush.ai_migrate_chat"
    bl_label = "Show previous conversation"

    def execute(self, context):
        settings = context.scene.starlight_ai
        settings.transcript = "\n".join(f"{iface('You')} · {q}\n{iface('AI Assistant')} · {a}" for q,a in json.loads(settings.history))
        return {'FINISHED'}



def draw_chat_field(layout, settings, prop, lines, placeholder=""):
    if hasattr(layout, "textbox"):
        # Blender 5.3 draws the property name unless given an empty label.
        parameters = bpy.types.UILayout.bl_rna.functions["textbox"].parameters
        label = {"text": ""} if "text" in parameters else {}
        layout.textbox(settings, prop, initial_visible_lines=lines, placeholder=placeholder, **label)
    else:
        layout.prop(settings, prop, text="")



class AIPanel(bpy.types.Panel):
    bl_idname = "VIEW3D_PT_starlight_ai"
    bl_label = "AI Assistant"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Formations"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        addon = context.preferences.addons.get("ui_skybrush_studio")
        return bool(addon and addon.preferences.enable_experimental_features)

    def draw(self, context):
        s = context.scene.starlight_ai
        layout = self.layout
        controls = layout.column()
        controls.enabled = context.scene.session_uid not in _jobs
        controls.prop(s, "count")
        controls.prop(s, "dimension")
        for fields in ((("spacing","Spacing (m)"),("xy_speed","XY (m/s)"),("z_speed","Z (m/s)")),
                       (("speed","Speed (m/s)"),("accel","Acceleration (m/s²)"),("seconds","Duration (s)"))):
            row = controls.row(align=True)
            for prop, label in fields:
                row.prop(s, prop, text=label)
        controls.prop(s, "rig")
        row = controls.row(align=True)
        for prop, label in (("max_x","Length X"),("max_y","Width Y"),("max_z","Height Z"),("height","Center altitude")):
            row.prop(s, prop, text=label)
        row = controls.row(align=True)
        row.prop(s, "font_path")
        row.prop(s, "font_choice")
        row = controls.row(align=True)
        for prop in ("font_size","font_spacing","font_align"):
            row.prop(s, prop)
        controls.prop(s, "output", expand=True)
        layout.operator(ImportAssets.bl_idname,icon='IMPORT')
        layout.prop(s, "reference")
        layout.operator(LoadPack.bl_idname, icon='IMPORT')
        if s.transcript or s.history != "[]":
            layout.label(text="Chat history")
            if not s.transcript:
                layout.operator(MigrateChat.bl_idname)
            else:
                draw_chat_field(layout, s, "transcript", 8)
        row = layout.row(align=True)
        row.label(text="Describe your design")
        row.operator(AddPhotos.bl_idname, icon='IMAGE_DATA')
        for index, photo in enumerate(s.photos):
            row = layout.row(align=True)
            row.label(text=photo.name, icon='IMAGE_DATA')
            row.operator(RemovePhoto.bl_idname, text="", icon='X').index = index
        draw_chat_field(layout, s, "prompt", 7, "Describe the text, pattern or animation…")

        layout.operator(Generate.bl_idname)
        if s.status:
            layout.label(text=s.status)



def register():
    for cls in (ReferencePhoto,AISettings,AddPhotos,RemovePhoto,MigrateChat,LoadPack,RefreshModels,ImportAssets,Generate,Apply):
        bpy.utils.register_class(cls)
    bpy.types.Scene.starlight_ai = PointerProperty(type=AISettings)


def unregister():
    global _model_request, _model_status
    if _model_request and bpy.app.timers.is_registered(_model_request):
        bpy.app.timers.unregister(_model_request)
    _model_request = None
    _model_ids.clear()
    _model_status = ""
    for callback in _jobs.values():
        if bpy.app.timers.is_registered(callback):
            bpy.app.timers.unregister(callback)
    _jobs.clear()
    del bpy.types.Scene.starlight_ai
    for cls in (Apply,Generate,ImportAssets,RefreshModels,LoadPack,MigrateChat,RemovePhoto,AddPhotos,AISettings,ReferencePhoto):
        bpy.utils.unregister_class(cls)
