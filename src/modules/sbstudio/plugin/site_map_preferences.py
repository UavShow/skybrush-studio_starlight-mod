"""Shared BlenderGIS preferences layout (BlenderGIS, GPL-3.0-or-later)."""

def draw_preferences(self, layout):
    #SRS
    box = layout.box()
    box.label(text='Spatial Reference Systems')
    row = box.row().split(factor=0.5)
    row.prop(self, "predefCrs", text='')
    row.operator("bgis.add_predef_crs", icon='ADD')
    row.operator("bgis.edit_predef_crs", icon='PREFERENCES')
    row.operator("bgis.rmv_predef_crs", icon='REMOVE')
    row.operator("bgis.reset_predef_crs", icon='PLAY_REVERSE')

    #Basemaps
    box = layout.box()
    box.label(text='Basemaps')
    box.prop(self, "cacheFolder")
    row = box.row()
    row.prop(self, "zoomToMouse")
    row.prop(self, "lockObj")
    row.prop(self, "lockOrigin")
    row.prop(self, "synchOrj")
    row = box.row()
    row.prop(self, "resamplAlg")

    #IO
    box = layout.box()
    box.label(text='Import/Export')
    row = box.row().split(factor=0.5)
    split = row.split(factor=0.9, align=True)
    split.prop(self, "osmTags")
    split.operator("wm.url_open", icon='INFO').url = "http://wiki.openstreetmap.org/wiki/Map_Features"
    row.operator("bgis.add_osm_tag", icon='ADD')
    row.operator("bgis.edit_osm_tag", icon='PREFERENCES')
    row.operator("bgis.rmv_osm_tag", icon='REMOVE')
    row.operator("bgis.reset_osm_tags", icon='PLAY_REVERSE')
    row = box.row()
    row.prop(self, "mergeDoubles")
    row.prop(self, "adjust3Dview")
    row.prop(self, "forceTexturedSolid")

    #Network
    box = layout.box()
    box.label(text='Remote datasource')
    row = box.row().split(factor=0.5)
    row.prop(self, "overpassServer")
    row.operator("bgis.add_overpass_server", icon='ADD')
    row.operator("bgis.edit_overpass_server", icon='PREFERENCES')
    row.operator("bgis.rmv_overpass_server", icon='REMOVE')
    row.operator("bgis.reset_overpass_server", icon='PLAY_REVERSE')
    row = box.row().split(factor=0.5)
    row.prop(self, "demServer")
    row.operator("bgis.add_dem_server", icon='ADD')
    row.operator("bgis.edit_dem_server", icon='PREFERENCES')
    row.operator("bgis.rmv_dem_server", icon='REMOVE')
    row.operator("bgis.reset_dem_server", icon='PLAY_REVERSE')

    row = box.row().split(factor=0.2)
    row.label(text="Opentopography Api Key")
    row.prop(self, "opentopography_api_key")

    row = box.row().split(factor=0.2)
    row.label(text="MapTiler API Key")
    row.prop(self, "maptiler_api_key")

    #System
    box = layout.box()
    box.label(text='System')
    box.prop(self, "projEngine")
    box.prop(self, "imgEngine")
    box.prop(self, "logLevel")

