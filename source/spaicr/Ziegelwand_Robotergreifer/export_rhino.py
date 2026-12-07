import sys, json, math, collections
from pathlib import Path
from PIL import Image

ROOT=Path(__file__).parent
sys.path.insert(0,str(ROOT.parent/'P031_Rhino_Beschriftung'/'deps'))
import rhino3dm as r

data=json.loads((ROOT/'scene_geometry.json').read_text(encoding='utf8'))
model=r.File3dm()
model.ApplicationName='Codex - Bildbasierte Szenenmodellierung'
model.ApplicationDetails='Gekruemmte historische Ziegelwand mit Roboterhand, Greifer, Spiralbohrer und Pneumatikleitungen.'
model.Settings.ModelUnitSystem=r.UnitSystem.Millimeters
model.Settings.ModelAbsoluteTolerance=.01
model.Settings.ModelRelativeTolerance=.01
model.Settings.ModelAngleToleranceDegrees=1
model.Settings.PageUnitSystem=r.UnitSystem.Millimeters
model.Strings['Szene']='Ziegelentnahme aus einer gekruemmten Ziegelwand'
model.Strings['Referenz']='Nutzerfoto, 1080 x 1080 Pixel'
model.Strings['Massstab']='Nach Bild geschaetzt. Ziegel 235 x 113 x 70 mm; Achsradius der Wand 820 mm; Lagerfuge 12 mm.'
model.Strings['Darstellung']='Texturierte, einzeln bearbeitbare Polygonnetze. Gespeicherte Referenzperspektive und Gesamtansicht.'
model.Strings['Pose']='Oberster Ziegel um 135 mm angehoben, 38 mm nach vorn versetzt. Sichtbarer Handgelenkabschnitt gemaess Foto.'
model.Strings['Ebenen']='01_Wand / 02_Roboter / 03_Staub. Staub kann bei Bedarf ausgeblendet werden.'

def srgb(c):return max(0,min(255,round((12.92*c if c<=.0031308 else 1.055*c**(1/2.4)-.055)*255)))
def color(c):return tuple(srgb(v) for v in c[:3])+(255,)

layercolors={
    '01_Wand':(150,72,48,255),'02_Roboter':(164,172,178,255),'03_Staub':(196,189,170,255),
    'Entnommener_Ziegel':(178,81,48,255),'Moertelfugen':(170,165,148,255),'Moertelreste':(186,179,161,255),
    'Werkzeughalter':(230,180,4,255),'Pneumatik':(0,116,232,255),'Kabel':(25,28,30,255),
    'Greifbacken':(103,112,112,255),'Bohrer':(190,197,200,255)
}
layers={}
def layer(path):
    if path in layers:return layers[path]
    parts=path.split('::');parent='::'.join(parts[:-1]);name=parts[-1]
    lay=r.Layer();lay.Name=name;lay.Color=layercolors.get(name,(161,163,158,255))
    if parent:lay.ParentLayerId=model.Layers[layer(parent)].Id
    lay.Visible=True;lay.Locked=False
    idx=model.Layers.Add(lay);layers[path]=idx;return idx

for path in ['01_Wand','02_Roboter','03_Staub']:layer(path)
materials={};teximages={};embedded=set()
for info in data['materials']:
    if info['name']=='Studio_Hintergrund':continue
    ma=r.Material();ma.Name=info['name'];ma.DiffuseColor=color(info['color'])
    ma.Transparency=1-info['alpha'];ma.Shine=max(0,(1-info['rough'])*170)
    ma.Reflectivity=info['metal']*.8
    ma.SpecularColor=(190,193,195,255) if info['metal']>.5 else (70,70,70,255)
    ma.ToPhysicallyBased();pbr=ma.PhysicallyBased
    pbr.BaseColor=tuple([srgb(v)/255 for v in info['color'][:3]]+[1])
    pbr.Metallic=info['metal'];pbr.Roughness=info['rough'];pbr.Opacity=info['alpha']
    for role,field in [('diffuse','texture'),('bump','bump')]:
        if not info.get(field):continue
        src=Path(info[field]);relative='Texturen/'+src.name
        tx=r.Texture();tx.FileName=relative;tx.Enabled=True
        if role=='diffuse':
            ma.SetBitmapTexture(tx)
            teximages[info['name']]=Image.open(src).convert('RGB')
            # The bitmap is the full base color, with no tint.
            pbr.BaseColor=(1.,1.,1.,1.)
        else:ma.SetBumpTexture(tx)
        if relative not in embedded:
            ef=r.EmbeddedFile.Read(str(src));assert ef and ef.Length>0
            ef.Filename=relative;model.EmbeddedFiles.Add(ef);embedded.add(relative)
    ma.SetUserString('Materialquelle','Prozedural angelegte Oberflaechen nach Nutzerfoto')
    materials[info['name']]=model.Materials.Add(ma)

groups={}
def group(name):
    if name not in groups:
        g=r.Group();g.Name=name;model.Groups.Add(g);groups[name]=len(model.Groups)-1
    return groups[name]

invalid=[];open_meshes=[];objects=[]
for rec in data['objects']:
    me=r.Mesh()
    for v in rec['vertices']:me.Vertices.Add(*v)
    for f in rec['faces']:
        if len(f)==3:me.Faces.AddFace(*f)
        elif len(f)==4:me.Faces.AddFace(*f)
    for uv in rec['uv']:me.TextureCoordinates.__add__(*uv)
    # Vertex colors also preserve the brick pattern in Rhino's shaded display.
    if rec['material'] in teximages:
        im=teximages[rec['material']];w,h=im.size
        for u,v in rec['uv']:
            rgb=im.getpixel((min(w-1,max(0,int(u*w))),min(h-1,max(0,int((1-v)*h)))))
            me.VertexColors.Add(*rgb)
    me.Normals.ComputeNormals();me.Compact()
    if not me.IsValid:invalid.append([rec['name'],str(me.IsValidWithLog)])
    if not me.IsClosed:open_meshes.append(rec['name'])
    a=r.ObjectAttributes();a.Name=rec['name'];a.LayerIndex=layer(rec['layer'])
    a.MaterialIndex=materials[rec['material']];a.MaterialSource=r.ObjectMaterialSource.MaterialFromObject
    ma=model.Materials[a.MaterialIndex]
    a.ObjectColor=ma.DiffuseColor;a.ColorSource=r.ObjectColorSource.ColorFromObject
    a.WireDensity=-1
    a.SetUserString('Bauteil',rec['name']);a.SetUserString('Quelle','Bildbasierte Rekonstruktion')
    if rec.get('group'):a.AddToGroup(group(rec['group']))
    oid=model.Objects.AddMesh(me,a)
    objects.append((rec['name'],str(oid),len(rec['vertices']),len(rec['faces'])))

def view_from_camera(cam):
    view=r.ViewInfo();view.Name=cam['name'];vp=view.Viewport
    vp.SetCameraLocation(r.Point3d(*cam['position']))
    vp.SetCameraDirection(r.Vector3d(*cam['direction']))
    vp.SetCameraUp(r.Vector3d(*cam['up']))
    vp.ChangeToPerspectiveProjection(1,False,cam['lens'])
    half=18/cam['lens']
    vp.SetFrustum(-half,half,-half,half,1,100000)
    vp.SetScreenPort((0,1400,0,1400,0,1))
    vp.TargetPoint=r.Point3d(*cam['target'])
    return view

for i,cam in enumerate(data['cameras']):
    v=view_from_camera(cam);model.NamedViews.Add(v)
    if i==0:model.Views.Add(v)

rs=model.Settings.RenderSettings
rs.BackgroundColorTop=(171,177,181,255);rs.BackgroundColorBottom=(171,177,181,255)
rs.AmbientLight=(90,90,90,255);rs.RenderMeshEdges=False;rs.RenderCurves=False
rs.RenderAnnotations=False;rs.TransparentBackground=False
rs.Skylight.Enabled=True;rs.GroundPlane.Enabled=False;rs.UseViewportSize=True

path=ROOT/'Ziegelwand_Robotergreifer.3dm'
assert not invalid,invalid
assert model.Write(str(path),8),'Rhino-Datei konnte nicht geschrieben werden'
check=r.File3dm.Read(str(path));assert check
assert len(check.Objects)==len(objects)
assert len(check.EmbeddedFiles)==20
assert len(check.NamedViews)==2
assert check.Settings.ModelUnitSystem==r.UnitSystem.Millimeters
bad=[o.Attributes.Name for o in check.Objects if not o.Geometry.IsValid]
assert not bad,bad
bounds=[o.Geometry.GetBoundingBox() for o in check.Objects]
bmin=[min(getattr(b.Min,k) for b in bounds) for k in ['X','Y','Z']]
bmax=[max(getattr(b.Max,k) for b in bounds) for k in ['X','Y','Z']]
report=dict(file=path.name,bytes=path.stat().st_size,units='Millimeter',objects=len(check.Objects),
    layers=len(check.Layers),materials=len(check.Materials),embedded_textures=len(check.EmbeddedFiles),
    named_views=[v.Name for v in check.NamedViews],vertices=sum(o[2] for o in objects),faces=sum(o[3] for o in objects),
    invalid_meshes=bad,open_meshes=open_meshes,bounding_box_mm=[bmin,bmax],
    object_layers=dict(collections.Counter(check.Layers[o.Attributes.LayerIndex].FullPath for o in check.Objects)))
(ROOT/'Modellpruefung.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf8')
print(json.dumps(report,indent=2,ensure_ascii=False),flush=True)
