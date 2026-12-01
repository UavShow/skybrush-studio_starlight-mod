"""Scene map controls and metre-based imagery placement."""
import addon_utils
import importlib
import hashlib
import numpy as np
import json
import math
import re
from tempfile import TemporaryDirectory
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import bpy
from bpy.app.translations import pgettext_iface as iface
from .site_map_preferences import draw_preferences
from bpy.props import BoolProperty, FloatProperty, StringProperty, PointerProperty


def fetch(url):
    request = Request(url, headers={'User-Agent': 'StarlightStudio/1.3.5 (Blender scene mapping)'})
    with urlopen(request, timeout=30) as response:
        return response.read()


def parse_coordinates(query):
    decimal = re.fullmatch(r"\s*([+-]?\d+(?:\.\d+)?)\s*[,，]\s*([+-]?\d+(?:\.\d+)?)\s*", query)
    if decimal:
        return tuple(map(float, decimal.groups()))
    parts = re.findall(r"(\d+(?:\.\d+)?)°\s*(\d+(?:\.\d+)?)[′']\s*(\d+(?:\.\d+)?)[\"″]\s*([NSEW])", query.upper())
    if len(parts) == 2:
        coordinates = {}
        for degrees, minutes, seconds, direction in parts:
            if float(minutes) >= 60 or float(seconds) >= 60:
                raise ValueError('Coordinate minutes and seconds must be below 60')
            value = float(degrees) + float(minutes)/60 + float(seconds)/3600
            coordinates['lat' if direction in 'NS' else 'lon'] = value * (-1 if direction in 'SW' else 1)
        if set(coordinates) == {'lat', 'lon'}:
            return coordinates['lat'], coordinates['lon']
    if '°' in query:
        raise ValueError('无法识别度分秒坐标，请使用 37°34\'26.8"N 140°05\'31.0"E 格式')
    return None


def amap_center(lat, lon):
    # GCJ-02 local offset for mainland mapping. Outside coverage use WGS84.
    if not (72.004 <= lon <= 137.8347 and 0.8293 <= lat <= 55.8271):
        return lat, lon
    x, y = lon - 105, lat - 35
    pi, sin = math.pi, math.sin
    common = (20*sin(6*x*pi) + 20*sin(2*x*pi))*2/3
    north = -100+2*x+3*y+0.2*y*y+0.1*x*y+0.2*math.sqrt(abs(x))+common
    north += (20*sin(y*pi)+40*sin(y*pi/3)+160*sin(y*pi/12)+320*sin(y*pi/30))*2/3
    east = 300+x+2*y+0.1*x*x+0.1*x*y+0.1*math.sqrt(abs(x))+common
    east += (20*sin(x*pi)+40*sin(x*pi/3)+150*sin(x*pi/12)+300*sin(x*pi/30))*2/3
    rad = math.radians(lat)
    ecc = 0.006693421622965943
    magic = 1-ecc*sin(rad)**2
    return (lat+math.degrees(north*magic**1.5/(6378245*(1-ecc))),
            lon+math.degrees(east*math.sqrt(magic)/(6378245*math.cos(rad))))


def load_tile_image(settings, x, y, dx, dy):
    if settings.provider != 'ESRI':
        with TemporaryDirectory(prefix='starlight-map-') as temporary:
            return load_available_level(settings, x, y, dx, dy, Path(temporary))
    folder = Path(bpy.path.abspath(settings.cache if settings.is_property_set("cache") else gis_preferences().cacheFolder))
    folder.mkdir(parents=True, exist_ok=True)
    return load_available_level(settings, x, y, dx, dy, folder)


def load_available_level(settings, x, y, dx, dy, folder):
    for zoom in range(min(settings.zoom, 19), -1, -1):
        image = load_tile_level(settings, x, y, dx, dy, zoom, folder)
        if image is not None:
            return image, zoom
    raise ValueError('No imagery available for this area')


# Esri returns this JPEG with HTTP 200 for unavailable imagery.
ESRI_NO_DATA_SHA256 = '9eafd300d61393184a4abc1d458564cfd1cd9b6f9c4e9c74687045c0a0e5b858'


def read_tile(folder, url):
    path = folder / (hashlib.sha256(url.encode()).hexdigest()+'.jpg')
    if not path.exists():
        try:
            data = fetch(url)
        except HTTPError as error:
            if error.code in (204, 404, 410):
                return None
            raise
        if not data or hashlib.sha256(data).hexdigest() == ESRI_NO_DATA_SHA256:
            return None
        temporary = path.with_suffix('.tmp')
        temporary.write_bytes(data)
        temporary.replace(path)
    elif hashlib.sha256(path.read_bytes()).hexdigest() == ESRI_NO_DATA_SHA256:
        return None
    tile = bpy.data.images.load(str(path), check_existing=False)
    try:
        if tuple(tile.size) != (256,256):
            raise ValueError('Invalid tile dimensions')
        pixels = np.empty(256*256*4, dtype=np.float32)
        tile.pixels.foreach_get(pixels)
        return pixels.reshape(256,256,4)[::-1]
    finally:
        bpy.data.images.remove(tile)


def load_tile_level(settings, x, y, dx, dy, zoom, folder):
    world = 2 * math.pi * 6378137
    tile_size = world / (2**zoom)
    left, right = (x-dx+world/2)/tile_size, (x+dx+world/2)/tile_size
    top, bottom = (world/2-y-dy)/tile_size, (world/2-y+dy)/tile_size
    if (math.ceil(right)-math.floor(left))*(math.ceil(bottom)-math.floor(top)) > 324:
        return None
    col0, row0 = math.floor(left), math.floor(top)
    cols, rows = math.ceil(right)-col0, math.ceil(bottom)-row0
    mosaic = np.empty((rows*256, cols*256, 4), dtype=np.uint8)
    service = 'https://server.arcgisonline.com/ArcGIS/rest/services/'
    suffix = '/MapServer/tile/{z}/{y}/{x}'
    reference = service + 'Reference/World_Transportation' + suffix
    places = service + 'Reference/World_Boundaries_and_Places' + suffix
    template = settings.tile_url if settings.base_map == 'SAT' else service + 'World_Street_Map' + suffix
    layers = ((settings.labels, reference), (settings.place_labels, places))
    if settings.provider == 'GOOGLE':
        style = 'm' if settings.base_map == 'ROAD' else ('y' if settings.hybrid else 's')
        template = 'https://mt0.google.com/vt/lyrs=' + style + '&x={x}&y={y}&z={z}'
        layers = ()
    elif settings.provider == 'AMAP':
        endpoint = 'https://webst01.is.autonavi.com/appmaptile?x={x}&y={y}&z={z}&style='
        template = endpoint + ('7' if settings.base_map == 'ROAD' else '6')
        layers = ((settings.hybrid, endpoint + '8'),)
    for row in range(rows):
        for col in range(cols):
            url = template.format(z=zoom, x=(col0+col) % (2**zoom), y=row0+row)
            pixels = read_tile(folder, url)
            if pixels is None or not pixels[:,:,3].any():
                return None
            for enabled, layer in layers:
                if not enabled or settings.base_map != 'SAT':
                    continue
                overlay = read_tile(folder, layer.format(z=zoom, x=(col0+col) % (2**zoom), y=row0+row))
                if overlay is not None:
                    alpha = overlay[:,:,3:4]
                    pixels[:,:,:3] = pixels[:,:,:3]*(1-alpha) + overlay[:,:,:3]*alpha
            mosaic[row*256:(row+1)*256,col*256:(col+1)*256] = np.rint(pixels*255)
    width = min(4608, max(1, round((right-left)*256)))
    height = min(4608, max(1, round((bottom-top)*256)))
    xs = np.clip(((left-col0)*256 + (np.arange(width)+0.5)*(right-left)*256/width).astype(int),0,cols*256-1)
    ys = np.clip(((top-row0)*256 + (np.arange(height)+0.5)*(bottom-top)*256/height).astype(int),0,rows*256-1)
    pixels = mosaic[ys[:,None],xs[None,:]][::-1].copy()
    image = bpy.data.images.new('场地地图影像', width=width, height=height)
    image.pixels.foreach_set((pixels.astype(np.float32) / 255).ravel())
    if settings.provider == 'ESRI':
        image.pack()
    return image


def update_uv(settings, context):
    obj = settings.map_object
    if not obj or not obj.data.uv_layers:
        return
    width, height = obj['map_width'], obj['map_height']
    angle = settings.rotation
    c, s = math.cos(angle), math.sin(angle)
    corners = [(-width/2, -height/2), (width/2, -height/2), (width/2, height/2), (-width/2, height/2)]
    uv = []
    for x, y in corners:
        x, y = c*x-s*y+settings.offset_x, s*x+c*y+settings.offset_y
        if abs(x) > width or abs(y) > height:
            settings.status = 'Offset exceeds map bounds. Reduce the offset or reload.'
            return
        uv.append((0.5+x/(2*width), 0.5+y/(2*height)))
    for loop in obj.data.loops:
        obj.data.uv_layers.active.data[loop.index].uv = uv[loop.vertex_index]
    settings.status = 'Map ready'


def update_transparency(settings, context):
    obj = settings.map_object
    if obj is None or obj.active_material is None:
        return
    material = obj.active_material
    if not material.node_tree:
        return
    shader = next((n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if shader is None:
        return
    opacity = 1 - settings.transparency / 100
    shader.inputs['Alpha'].default_value = opacity
    material.diffuse_color[3] = opacity
    if settings.transparency and context.area and context.area.type == 'VIEW_3D':
        shading = context.space_data.shading
        if shading.type == 'SOLID':
            shading.type = 'MATERIAL'


class SiteMapSettings(bpy.types.PropertyGroup):
    provider: bpy.props.EnumProperty(name='Map provider', items=[('ESRI','Esri',''),('AMAP','Amap',''),('GOOGLE','Google','')])
    hybrid: BoolProperty(name='Road and place labels')
    base_map: bpy.props.EnumProperty(name='Base map', items=[('SAT','Satellite imagery',''),('ROAD','Street map','')])
    labels: BoolProperty(name='Overlay roads and road names')
    place_labels: BoolProperty(name='Overlay place names and boundaries')
    transparency: FloatProperty(name='Map transparency', subtype='PERCENTAGE', min=0, max=100, default=0, update=update_transparency)
    width: FloatProperty(name='Width (m)', default=100, min=10, max=10000)
    height: FloatProperty(name='Length (m)', default=100, min=10, max=10000)
    query: StringProperty(name='Place or latitude, longitude')
    results: StringProperty(default='[]')
    latitude: FloatProperty(default=0, precision=6)
    longitude: FloatProperty(default=0, precision=6)
    selected: BoolProperty(default=False)
    offset_x: FloatProperty(name='East-west offset (m)', update=update_uv)
    offset_y: FloatProperty(name='North-south offset (m)', update=update_uv)
    rotation: FloatProperty(name='Map rotation', subtype='ANGLE', update=update_uv)
    adjusting: BoolProperty(name='Adjust map', default=False)
    preferences: BoolProperty(name='Map preferences', default=False)
    cache: StringProperty(name='Cache directory', subtype='DIR_PATH', default='//map-cache')
    search_url: StringProperty(name='Place search service', default='https://nominatim.openstreetmap.org/search')
    zoom: bpy.props.IntProperty(name='Map zoom level', default=19, min=1, max=19)
    tile_url: StringProperty(name='Imagery tile service', default='https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}')
    status: StringProperty()
    map_object: PointerProperty(type=bpy.types.Object)


class SearchSiteMap(bpy.types.Operator):
    bl_idname = 'skybrush.search_site_map'
    bl_label = 'Search places'

    def execute(self, context):
        settings = context.scene.skybrush_site_map
        query = settings.query.strip()
        settings.results = '[]'
        settings.selected = False
        try:
            coords = parse_coordinates(query)
            if coords is not None:
                lat, lon = coords
                if not (-85 <= lat <= 85 and -180 <= lon <= 180):
                    raise ValueError('Latitude must be within ±85 and longitude within ±180')
                results = [{'display_name': query, 'lat': lat, 'lon': lon}]
            else:
                if not query:
                    raise ValueError('Enter a place or latitude, longitude')
                url = settings.search_url + '?' + urlencode({'q': query, 'format': 'jsonv2', 'limit': 5, 'accept-language': 'zh-CN'})
                results = json.loads(fetch(url))
            settings.results = json.dumps(results)
            settings.status = 'Select a search result' if results else 'No places found. Add a city or address.'
        except Exception as error:
            settings.status = iface('Place search failed: {}').format(iface(str(error)))
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


class LoadSiteMap(bpy.types.Operator):
    bl_idname = 'skybrush.load_site_map'
    bl_label = 'Load map'
    bl_options = {'REGISTER', 'UNDO'}
    result_index: bpy.props.IntProperty(default=-1)

    def execute(self, context):
        settings = context.scene.skybrush_site_map
        try:
            if self.result_index >= 0:
                result = json.loads(settings.results)[self.result_index]
                lat, lon = float(result['lat']), float(result['lon'])
            elif settings.selected:
                lat, lon = settings.latitude, settings.longitude
            else:
                raise ValueError('Search for and select a place first')
            if abs(lat) > 85:
                raise ValueError('Supported latitude range: −85 to 85')
            # Local ground distances are converted to Web Mercator at the centre.
            radius = 6378137.0
            scale = 1 / math.cos(math.radians(lat))
            tile_lat, tile_lon = amap_center(lat, lon) if settings.provider == "AMAP" else (lat, lon)
            x = radius * math.radians(tile_lon)
            y = radius * math.log(math.tan(math.pi/4+math.radians(tile_lat)/2))
            dx, dy = settings.width*scale, settings.height*scale
            image, zoom = load_tile_image(settings, x, y, dx, dy)
            unit = context.scene.unit_settings.scale_length
            w, h = settings.width/unit, settings.height/unit
            mesh = bpy.data.meshes.new('场地地图')
            mesh.from_pydata([(-w/2,-h/2,0), (w/2,-h/2,0), (w/2,h/2,0), (-w/2,h/2,0)], [], [(0,1,2,3)])
            mesh.uv_layers.new()
            obj = bpy.data.objects.new('场地地图', mesh)
            obj['map_width'], obj['map_height'] = settings.width, settings.height
            material = bpy.data.materials.new('场地地图影像')
            material.use_nodes = True
            nodes = material.node_tree.nodes
            texture = nodes.new('ShaderNodeTexImage')
            texture.image = image
            shader = next((node for node in nodes if node.type == 'BSDF_PRINCIPLED'), None)
            if shader is None:
                shader = nodes.new('ShaderNodeBsdfPrincipled')
                output = next((node for node in nodes if node.type == 'OUTPUT_MATERIAL'), None)
                if output is None:
                    output = nodes.new('ShaderNodeOutputMaterial')
                material.node_tree.links.new(shader.outputs[0], output.inputs['Surface'])
            nodes.active = texture
            shader.inputs['Base Color'].default_value = (0, 0, 0, 1)
            shader.inputs['Specular IOR Level'].default_value = 0
            shader.inputs['Emission Strength'].default_value = 1
            material.node_tree.links.new(texture.outputs['Color'], shader.inputs['Emission Color'])
            material.surface_render_method = 'BLENDED'
            mesh.materials.append(material)
            context.scene.collection.objects.link(obj)
            if gis_preferences().forceTexturedSolid and context.area and context.area.type == 'VIEW_3D':
                context.space_data.shading.color_type = 'TEXTURE'
            old = settings.map_object
            settings.map_object = obj
            update_transparency(settings, context)
            same_location = old and abs(settings.latitude-lat)<1e-5 and abs(settings.longitude-lon)<1e-5
            settings.latitude, settings.longitude = lat, lon
            settings.selected = True
            if not same_location:
                settings.offset_x = settings.offset_y = settings.rotation = 0
            update_uv(settings, context)
            if old:
                bpy.data.objects.remove(old, do_unlink=True)
            settings.status = iface('{} map loaded · zoom {} · {:.2f} m/pixel').format(settings.provider, zoom, 2*settings.width/image.size[0])
        except Exception as error:
            settings.status = iface('Could not load map imagery: {}').format(iface(str(error)))
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


class LoadGISLayer(bpy.types.Operator):
    bl_idname = 'skybrush.load_gis_layer'
    bl_label = 'Load geographic layer'
    layer: bpy.props.EnumProperty(items=[('DEM', 'Elevation', ''), ('OSM', 'OSM', '')])

    def execute(self, context):
        settings = context.scene.skybrush_site_map
        obj = settings.map_object
        if not obj:
            return {'CANCELLED'}
        if settings.rotation or settings.offset_x or settings.offset_y:
            self.report({'ERROR'}, 'Reset map offsets and rotation before loading layers')
            return {'CANCELLED'}
        module = importlib.import_module(gis_name + '.geoscene')
        scene = module.GeoScene(context.scene)
        crs = gis_preferences().predefCrs
        if crs == 'EPSG:4326':
            self.report({'ERROR'}, 'Select a projected coordinate system in meters')
            return {'CANCELLED'}
        lon, lat = settings.longitude, settings.latitude
        try:
            x, y = module.reprojPt(4326, crs, lon, lat)
            scale = context.scene.unit_settings.scale_length
            if crs == 'EPSG:3857':
                scale /= math.cos(math.radians(lat))
            if scene.isPartiallyGeoref and (scene.crs != crs or not scene.hasOriginPrj or
                    math.hypot(scene.crsx-x, scene.crsy-y) > 0.1 or abs(scene.scale-scale) > 1e-5):
                raise ValueError('Map and scene georeferencing differ. Check origin, scale and projection.')
            scene.crs = crs
            scene.setOriginPrj(x, y)
            scene.scale = scale
            for selected in context.selected_objects:
                selected.select_set(False)
            obj.select_set(True)
            context.view_layer.objects.active = obj
            operator = bpy.ops.importgis.dem_query if self.layer == 'DEM' else bpy.ops.importgis.osm_query
            result = operator('INVOKE_DEFAULT')
            return {'CANCELLED'} if 'CANCELLED' in result else {'FINISHED'}
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}


def draw(layout, context):
    settings = context.scene.skybrush_site_map
    box = layout.box()
    box.label(text='Site Map')
    row = box.row(align=True)
    row.prop(settings, 'width')
    row.prop(settings, 'height')
    box.prop(settings, 'provider', expand=True)
    box.prop(settings, 'base_map', expand=True)
    if settings.base_map == 'SAT':
        if settings.provider == 'ESRI':
            box.prop(settings, 'labels')
            box.prop(settings, 'place_labels')
        else:
            box.prop(settings, 'hybrid')
    box.prop(settings, 'transparency', slider=True)
    box.prop(settings, 'query')
    box.operator(SearchSiteMap.bl_idname)
    for index, result in enumerate(json.loads(settings.results)):
        op = box.operator(LoadSiteMap.bl_idname, text=result['display_name'])
        op.result_index = index
    if settings.selected:
        box.operator(LoadSiteMap.bl_idname, text='Reload current location')
        box.prop(settings, 'adjusting', toggle=True)
        if settings.adjusting:
            box.prop(settings, 'offset_x')
            box.prop(settings, 'offset_y')
            box.prop(settings, 'rotation')
    if settings.map_object:
        row = box.row(align=True)
        row.operator(LoadGISLayer.bl_idname, text='Load terrain elevation').layer = 'DEM'
        row.operator(LoadGISLayer.bl_idname, text='Load OSM buildings and features').layer = 'OSM'
    if settings.status:
        box.label(text=settings.status)
    box.prop(settings, 'preferences', icon='TRIA_DOWN' if settings.preferences else 'TRIA_RIGHT', emboss=False)
    if settings.preferences:
        draw_preferences(gis_preferences(), box)
        if settings.is_property_set('cache'):
            box.prop(settings, 'cache', text='Scene imagery cache override')
        box.prop(settings, 'search_url')
        box.prop(settings, 'tile_url')
        box.prop(settings, 'zoom')
        box.label(text='Coordinate order: latitude, longitude (WGS84)')
        box.label(text=iface('Map provider: {}').format(settings.provider))


classes = (SiteMapSettings, SearchSiteMap, LoadSiteMap, LoadGISLayer)

gis_name = 'starlight_gis'
owns_gis = False


def gis_preferences():
    if gis_name == "starlight_gis":
        return bpy.context.preferences.addons["ui_skybrush_studio"].preferences.gis
    return bpy.context.preferences.addons[gis_name].preferences


def register():
    global gis_name, owns_gis
    gis_name = next((item.module for item in bpy.context.preferences.addons
                     if item.module.lower().startswith('blendergis') and addon_utils.check(item.module)[1]),
                    'starlight_gis')
    owns_gis = gis_name == "starlight_gis"
    if owns_gis:
        importlib.import_module(gis_name).register()
    addons = bpy.context.preferences.addons
    legacy = addons.get("starlight_gis")
    if legacy is not None:
        # Register the former preference ID briefly to read its stored values.
        from starlight_gis.prefs import BGIS_PREFS

        class LegacyGISPreferences(bpy.types.AddonPreferences):
            bl_idname = "starlight_gis"
            __annotations__ = BGIS_PREFS.__annotations__.copy()

        bpy.utils.register_class(LegacyGISPreferences)
        try:
            if owns_gis:
                target = gis_preferences()
                for key in BGIS_PREFS.__annotations__:
                    if legacy.preferences.is_property_set(key) and not target.is_property_set(key):
                        setattr(target, key, getattr(legacy.preferences, key))
        finally:
            bpy.utils.unregister_class(LegacyGISPreferences)
        addons.remove(legacy)
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.skybrush_site_map = PointerProperty(type=SiteMapSettings)


def unregister():
    del bpy.types.Scene.skybrush_site_map
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    if owns_gis:
        importlib.import_module(gis_name).unregister()
