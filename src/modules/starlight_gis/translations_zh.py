"""Chinese interface translations for BlenderGIS."""
import bpy

_TRANSLATIONS = {
    'Spatial Reference Systems': '空间参考系统', 'Basemaps': '地图底图', 'Cache folder': '缓存文件夹',
    'Zoom to mouse': '以鼠标位置缩放', 'Lock objects': '锁定物体地理位置', 'Lock origin': '锁定原点',
    'Synch. lat/long': '同步经纬度', 'Resampling method': '重采样方法', 'Nearest Neighboor': '最近邻',
    'Bilinear': '双线性', 'Cubic': '三次插值', 'Cubic Spline': '三次样条',
    'Import/Export': '导入与导出', 'OSM tags': 'OSM 标签', 'Merge duplicate vertices': '合并重复顶点',
    'Adjust 3D view': '调整 3D 视图', 'Force textured solid shading': '启用纹理显示',
    'Remote datasource': '远程数据源', 'Overpass server': 'Overpass 服务器', 'Elevation server': '高程服务器',
    'Opentopography Api Key': 'OpenTopography API 密钥', 'MapTiler API Key': 'MapTiler API 密钥',
    'Projection engine': '投影引擎', 'Image processing engine': '图像处理引擎', 'Auto detect': '自动检测',
    'Logging level': '日志级别', 'Edit': '编辑', 'Rest': '重置', 'Reset': '重置',
    'Web geodata': '在线地理数据', 'Basemap': '地图底图', 'Get OSM': '获取 OSM 数据',
    'Get elevation (SRTM)': '获取高程（SRTM）', 'Import': '导入', 'Export': '导出',
    'Georeferenced raster (.tif .jpg .jp2 .png)': '地理参考栅格（.tif .jpg .jp2 .png）',
    'Open Street Map xml (.osm)': 'OpenStreetMap 数据（.osm）', 'Camera': '相机', 'Mesh': '网格',
    'Object': '物体', 'Nodes': '节点', 'Logs': '日志', 'Terrain analysis': '地形分析',
    'Georender': '地理参考渲染', 'Geophotos': '地理照片', 'Drop': '贴合地面',
    'Delaunay': '德劳内三角剖分', 'Voronoi': '沃罗诺伊图', 'Earth curvature correction': '地球曲率修正',
    'Map': '地图', 'Grid': '网格', 'Layer': '图层', 'Source': '来源', 'Server': '服务器',
    'Go to': '搜索地点', 'Zoom level': '缩放级别', 'Center to existing objects': '以现有物体为中心',
    'Tile matrix set': '瓦片矩阵集', '(No raster reprojection support)': '（不支持栅格重投影）',
    'Map viewer': '地图浏览器', 'Map search': '搜索地图', 'Geoscene': '地理场景',
    'Geo-coordinates': '地理坐标', 'Scene georeferencing :': '场景地理参考', 'Not set': '未设置',
    'Origin:': '原点：', 'Map scale:': '地图比例：', 'Lon': '经度', 'Lat': '纬度',
    'Switch to': '切换到', 'Init origin': '初始化原点', 'Clear origin': '清除原点', 'Clear georef': '清除地理参考',
    'Import georaster': '导入地理栅格', 'Import OSM': '导入 OSM', 'Import SHP': '导入 SHP',
    'Raster CRS': '栅格坐标参考系', 'Mode': '模式', 'Subdivision': '细分', 'Objects': '物体',
    'Apply on existing mesh': '应用到现有网格', 'Clip to working extent': '裁剪到工作范围',
    'Smooth relief': '平滑地形', 'Fill nodata values': '填充无数据区域', 'Step': '采样步长',
    'Build faces': '生成面', 'Elevation source': '高程来源', 'Elevation from object': '从物体获取高程',
    'Elev. object': '高程物体', 'Separate objects': '分离物体', 'Buildings extrusion': '挤出建筑',
    'Default Height': '默认高度', 'Level height': '楼层高度', 'Random height threshold': '随机高度范围',
    'Tags': '标签', 'Type': '类型', 'File Path': '文件路径', 'Drop to Ground': '贴合地面',
    'Align to ground': '对齐地面', 'Align axis': '对齐轴', 'Use Origins': '使用物体原点',
    'Define a folder where to store Geopackage SQlite db': '选择用于存放地图缓存数据库的文件夹',
    'Zoom towards the mouse pointer position': '向鼠标指针所在位置缩放',
    'Do not move scene origin when panning map': '平移地图时保持场景原点不变',
    'Retain objects geolocation when moving map origin': '移动地图原点时保持物体的地理位置',
    'Keep geo origin synchronized with crs origin. Can be slow with remote reprojection services': '将地理原点与坐标系原点保持同步，使用远程转换服务时可能较慢',
    'Merge shared vertices between features when importing vector data': '导入矢量数据时合并要素之间共享的顶点',
    'Select a server that provides Digital Elevation Model datasource': '选择提供数字高程模型数据的服务器',
}

translations = {locale: {(context, source): target for source, target in _TRANSLATIONS.items()
                         for context in ('*', 'Operator')}
                for locale in ('zh_HANS', 'zh_CN')}

def register():
    bpy.app.translations.register(__package__, translations)

def unregister():
    bpy.app.translations.unregister(__package__)
