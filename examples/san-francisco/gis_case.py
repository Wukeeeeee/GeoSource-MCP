import json
import math
import sys
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr, osr
from qgis.core import (
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsLayoutExporter,
    QgsLayoutItemLabel, QgsLayoutItemMap, QgsLayoutItemScaleBar, QgsLayoutPoint, QgsLayoutSize,
    QgsPrintLayout, QgsProject, QgsRectangle, QgsVectorLayer,
)
from qgis.PyQt.QtGui import QColor, QImage

gdal.UseExceptions()
ogr.UseExceptions()

def stac_item():
    item = json.loads((inputs / 'stac.json').read_text(encoding='utf-8'))
    assert item['id'] == 'S2A_10SEG_20250709_0_L2A'
    return item

def vector(path):
    ds = ogr.Open(str(path))
    assert ds is not None, path
    return ds

def layers(name):
    ds = vector(out / (name + '.gpkg'))
    layer = ds.GetLayer()
    return ds, layer

def line_parts(g):
    if g.GetGeometryName() == 'LINESTRING':
        yield g
    else:
        for i in range(g.GetGeometryCount()):
            yield from line_parts(g.GetGeometryRef(i))

def origin():
    ds, ls = layers('roads-utm')
    ct = osr.CoordinateTransformation(crs(4326), crs(26910))
    x, y, _ = ct.TransformPoint(-122.44, 37.77)
    p = min(((u[0]-x)**2+(u[1]-y)**2,u[:2]) for f in ls
            for part in line_parts(f.GetGeometryRef()) for u in part.GetPoints())[1]
    (out / 'origin.txt').write_text(f'{p[0]:.12f},{p[1]:.12f}', encoding='ascii')
    print('origin EPSG:26910', p)
    app = QgsApplication([], False)
    app.initQgis()
    project = QgsProject.instance()
    project.setCrs(QgsCoordinateReferenceSystem('EPSG:26910'))
    project.setEllipsoid('NONE')
    assert project.write(str(out / 'network-context.qgz'))
    project.clear()

def crs(code):
    s = osr.SpatialReference()
    s.ImportFromEPSG(code)
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s

def map_project():
    app = QgsApplication([], False)
    app.initQgis()
    project = QgsProject.instance()
    project.setCrs(QgsCoordinateReferenceSystem('EPSG:26910'))
    project.setFilePathStorage(Qgis.FilePathType.Relative)
    for stem, label, color in [
        ('roads-utm','US Census TIGER roads','#b6bfcb'),
        ('buffers','250 m collision point buffers','#d37748'),
        ('reachable','1 km reachable street segments','#087a7e'),
    ]:
        layer=QgsVectorLayer(str(out / (stem+'.gpkg')),label,'ogr')
        assert layer.isValid()
        layer.renderer().symbol().setColor(QColor(color))
        project.addMapLayer(layer)
    layout = QgsPrintLayout(project)
    layout.initializeDefaults()
    layout.setName('San Francisco network case')
    project.layoutManager().addLayout(layout)
    area = QgsLayoutItemMap(layout)
    layout.addLayoutItem(area)
    area.attemptMove(QgsLayoutPoint(10,25))
    area.attemptResize(QgsLayoutSize(275,166))
    x,y=map(float,(out/'origin.txt').read_text().split(','))
    area.zoomToExtent(QgsRectangle(x-2500,y-1700,x+2500,y+1700))
    label=QgsLayoutItemLabel(layout)
    label.setText('San Francisco | 1 km street reachability and 250 m collision buffers')
    layout.addLayoutItem(label)
    label.attemptMove(QgsLayoutPoint(10,10))
    label.attemptResize(QgsLayoutSize(270,12))
    footer=QgsLayoutItemLabel(layout)
    footer.setText('Teal: reachable streets | Orange: buffers | Gray: road network')
    layout.addLayoutItem(footer)
    footer.attemptMove(QgsLayoutPoint(10,193))
    footer.attemptResize(QgsLayoutSize(270,10))
    source=QgsLayoutItemLabel(layout)
    source.setText('Sources: US Census TIGER/Line 2025 and DataSF SFPD traffic collisions. Distance only.')
    layout.addLayoutItem(source)
    source.attemptMove(QgsLayoutPoint(10,201))
    source.attemptResize(QgsLayoutSize(270,8))
    scale=QgsLayoutItemScaleBar(layout)
    scale.setStyle('Single Box')
    scale.setLinkedMap(area)
    scale.applyDefaultSize()
    scale.setUnits(Qgis.DistanceUnit.Meters)
    scale.setUnitsPerSegment(500)
    scale.setNumberOfSegments(2)
    scale.setNumberOfSegmentsLeft(0)
    scale.setUnitLabel('m')
    layout.addLayoutItem(scale)
    scale.attemptMove(QgsLayoutPoint(210,175))
    assert project.write(str(out/'san-francisco.qgz'))
    exporter=QgsLayoutExporter(layout)
    assert exporter.renderPageToImage(0, dpi=150).save(str(out/'san-francisco.png'))
    assert exporter.exportToPdf(str(out/'san-francisco.pdf'),
        QgsLayoutExporter.PdfExportSettings()) == QgsLayoutExporter.Success
    project.clear()
    assert project.read(str(out/'san-francisco.qgz'))
    assert len(project.mapLayers()) == 3 and all(l.isValid() for l in project.mapLayers().values())
    assert project.crs().authid() == 'EPSG:26910'
    assert project.layoutManager().layoutByName('San Francisco network case')
    image=QImage(str(out/'san-francisco.png'))
    assert not image.isNull() and image.width()>1000 and image.height()>700
    colors = {image.pixel(x,y) for x in range(50,image.width()-50,7) for y in range(100,image.height()-100,7)}
    assert len(colors)>20, len(colors)
    print('reopened 3 layers and layout; map dimensions/colors',image.width(),image.height(),len(colors))
    project.clear()

def rasters():
    dem=out/'dem-utm.tif'
    assert gdal.Warp(str(dem),str(inputs/'dem.tif'),dstSRS='EPSG:26910',xRes=30,yRes=30,resampleAlg='bilinear')
    for name in ('slope','aspect'):
        assert gdal.DEMProcessing(str(out/(name+'.tif')),str(dem),name,alg='Horn')
    item=stac_item()
    print('STAC item',item['id'])
    ct=osr.CoordinateTransformation(crs(4326),crs(32610))
    x,y,_=ct.TransformPoint(-122.44,37.77)
    x,y=round(x/10)*10,round(y/10)*10
    gdal.SetConfigOption('GDAL_DISABLE_READDIR_ON_OPEN','EMPTY_DIR')
    gdal.SetConfigOption('GDAL_HTTP_TIMEOUT','35')
    gdal.SetConfigOption('CPL_VSIL_CURL_ALLOWED_EXTENSIONS','.tif')
    arrays,meta={},{}
    for name in ('red','nir','scl'):
        a=item['assets'][name]
        print('GDAL Warp',name,a['href'],(x-1200,y-1200,x+1200,y+1200),flush=True)
        source=inputs/(name+'-original.tif')
        ds=gdal.Warp(str(out/(name+'.tif')),str(source) if source.exists() else '/vsicurl/'+a['href'],
                     dstSRS='EPSG:32610',outputBounds=(x-1200,y-1200,x+1200,y+1200),
                     xRes=10,yRes=10,resampleAlg='near')
        assert ds is not None, name
        arrays[name]=ds.ReadAsArray()
        meta[name]=a['raster:bands'][0]
    r,n=[arrays[k].astype('float64')*meta[k]['scale']+meta[k]['offset'] for k in ('red','nir')]
    valid=(arrays['red']!=meta['red']['nodata'])&(arrays['nir']!=meta['nir']['nodata'])
    valid &= np.isin(arrays['scl'],[4,5]) & (n>=0) & (r>=0) & ((n+r)>0)
    result=np.full(r.shape,-9999.,dtype='float32')
    result[valid]=((n[valid]-r[valid])/(n[valid]+r[valid])).astype('float32')
    ndvi=gdal.GetDriverByName('GTiff').Create(str(out/'ndvi.tif'),ds.RasterXSize,ds.RasterYSize,1,gdal.GDT_Float32)
    ndvi.SetSpatialRef(ds.GetSpatialRef())
    ndvi.SetGeoTransform(ds.GetGeoTransform())
    ndvi.GetRasterBand(1).SetNoDataValue(-9999)
    ndvi.GetRasterBand(1).WriteArray(result)
    ndvi = None
    print('NDVI finite accepted pixels',int(valid.sum()),'of',valid.size)

def verify():
    d=vector(inputs/'county.geojson'); l=d.GetLayer(); f=l.GetNextFeature()
    assert l.GetFeatureCount()==1 and f['GEOID']=='06075' and f.GetGeometryRef().IsValid()
    e=f.GetGeometryRef().GetEnvelope()
    assert -124<e[0]<-122 and 37<e[2]<38
    print('county GEOID, valid polygon and extent',f['GEOID'],e)
    d=vector(inputs/'collisions.geojson'); src=d.GetLayer()
    p,m=layers('collisions-utm'); b,buf=layers('buffers')
    assert src.GetFeatureCount()==m.GetFeatureCount()==buf.GetFeatureCount()==100
    assert m.GetSpatialRef().GetAuthorityCode(None)=='26910'
    inverse=osr.CoordinateTransformation(crs(26910),crs(4326))
    max_deg=max_area=0.
    point_geom=[f.GetGeometryRef().Clone() for f in m]
    for orig,proj,f in zip(src,point_geom,buf,strict=True):
        g=f.GetGeometryRef()
        assert g.IsValid() and g.Contains(proj)
        x,y,_=inverse.TransformPoint(proj.GetX(),proj.GetY())
        max_deg=max(max_deg,abs(x-orig.GetGeometryRef().GetX()),abs(y-orig.GetGeometryRef().GetY()))
        max_area=max(max_area,abs(g.GetArea()/(math.pi*250**2)-1))
    assert max_deg<1e-7 and max_area<0.001
    print('CRS error degrees, buffer max relative error',max_deg,max_area)
    c,clip=layers('clip'); j,inter=layers('intersection')
    a1=sum(f.GetGeometryRef().GetArea() for f in clip)
    a2=sum(f.GetGeometryRef().GetArea() for f in inter)
    assert 0<a1<=100*math.pi*250**2 and abs(a1-a2)<1.
    assert all(f['sup_dist'] is not None and f.GetGeometryRef().IsValid() for f in inter)
    print('clip/intersection count and areas',clip.GetFeatureCount(),inter.GetFeatureCount(),a1,a2)
    r,reach=layers('reachable')
    x,y=map(float,(out/'origin.txt').read_text().split(','))
    lines=[f.GetGeometryRef().Clone() for f in reach]
    assert len(lines)==1
    segment_points=[p for g in line_parts(lines[0]) for p in g.GetPoints()]
    distance=max(math.hypot(p[0]-x,p[1]-y) for p in segment_points)
    assert 100<distance<=1000.01 and lines[0].Length()>1000
    print('network segments, sum length, max straight-line distance',lines[0].GetGeometryCount(),lines[0].Length(),distance)
    for name in ('slope','aspect'):
        dst=gdal.Open(str(out/(name+'.tif')))
        band=dst.GetRasterBand(1)
        a=band.ReadAsArray(); good=a!=band.GetNoDataValue()
        assert good.sum()>0 and not good.all()
        assert a[good].min()>=0 and a[good].max()<=(90 if name=='slope' else 360)
        dem=gdal.Open(str(out/'dem-utm.tif')).ReadAsArray()
        candidates=np.argwhere(good & (a>1) & (a<75)) if name=='slope' else np.argwhere(good)
        assert len(candidates)>20
        errors=[]
        for row,col in candidates[::max(1,len(candidates)//40)]:
            w=dem[row-1:row+2,col-1:col+2].astype(float)
            if w.shape!=(3,3) or np.any(w<=-9999): continue
            dx=np.dot(w[:,2]-w[:,0],[1,2,1])/240
            dy=np.dot(w[2,:]-w[0,:],[1,2,1])/240
            expect=(math.degrees(math.atan(math.hypot(dx,dy))) if name=='slope'
                    else math.degrees(math.atan2(-dx,dy))%360)
            err=abs(expect-float(a[row,col])); errors.append(err if name=='slope' else min(err,360-err))
        assert len(errors)>20 and max(errors)<1e-3,(name,max(errors))
        print(name,'valid range/count/reference maximum error',float(a[good].min()),float(a[good].max()),int(good.sum()),max(errors))
    opened={k:gdal.Open(str(out/(k+'.tif'))) for k in ('red','nir','scl','ndvi')}
    granule=stac_item()
    a=opened['ndvi'].ReadAsArray()
    good=a!=-9999
    assert good.sum()>0 and not good.all() and abs(a[good]).max()<=1
    assert len({ds.GetGeoTransform() for ds in opened.values()})==1
    for y,x in np.argwhere(good)[::max(1,int(good.sum())//50)]:
        vals=[opened[k].GetRasterBand(1).ReadAsArray(int(x),int(y),1,1).item() for k in ('red','nir','scl')]
        reflectance=[]
        for k,v in zip(('red','nir'),vals):
            meta=granule['assets'][k]['raster:bands'][0]
            reflectance.append(v*meta['scale']+meta['offset'])
        red,nir=reflectance
        assert vals[2] in (4,5) and abs(float(a[y,x])-(nir-red)/(nir+red))<1e-6
    print('NDVI valid pixels, range',int(good.sum()),float(a[good].min()),float(a[good].max()))

if __name__=='__main__':
    root = Path(sys.argv[2]).resolve()
    inputs, out = root / 'input', root / 'output'
    {'origin':origin,'map':map_project,'rasters':rasters,'verify':verify}[sys.argv[1]]()
