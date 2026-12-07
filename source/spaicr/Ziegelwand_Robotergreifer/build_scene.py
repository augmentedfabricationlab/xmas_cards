import bpy, math, random, json, sys, os
from pathlib import Path
from mathutils import Vector, Matrix
from mathutils.noise import noise_vector, noise

ROOT=Path(__file__).parent
S=.001
random.seed(1409)
bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete(use_global=False)
for data in list(bpy.data.materials): bpy.data.materials.remove(data)
scene=bpy.context.scene
scene.unit_settings.system='METRIC'
scene.unit_settings.scale_length=1
MATS={}; GROUPS={}; EXPORT=[]

def vec(p): return Vector(p)*S
def mat(name,color,metal=0,rough=.5,texture=None,bump=None,alpha=1):
    m=bpy.data.materials.new(name);m.use_nodes=True
    m.diffuse_color=(*color,alpha)
    m['metal']=metal;m['rough']=rough;m['alpha']=alpha
    nt=m.node_tree;p=nt.nodes.get('Principled BSDF')
    p.inputs['Base Color'].default_value=(*color,1)
    p.inputs['Metallic'].default_value=metal
    p.inputs['Roughness'].default_value=rough
    p.inputs['Alpha'].default_value=alpha
    if texture:
        m['texture']=str(texture)
        t=nt.nodes.new('ShaderNodeTexImage');t.image=bpy.data.images.load(str(texture))
        nt.links.new(t.outputs['Color'],p.inputs['Base Color'])
    if bump:
        m['bump']=str(bump)
        t=nt.nodes.new('ShaderNodeTexImage');t.image=bpy.data.images.load(str(bump));t.image.colorspace_settings.name='Non-Color'
        b=nt.nodes.new('ShaderNodeBump');b.inputs['Strength'].default_value=.5;b.inputs['Distance'].default_value=.0014
        nt.links.new(t.outputs['Color'],b.inputs['Height']);nt.links.new(b.outputs['Normal'],p.inputs['Normal'])
    elif name.startswith('Moertel'):
        t=nt.nodes.new('ShaderNodeTexNoise');t.inputs['Scale'].default_value=110
        b=nt.nodes.new('ShaderNodeBump');b.inputs['Strength'].default_value=.45;b.inputs['Distance'].default_value=.0017
        nt.links.new(t.outputs['Fac'],b.inputs['Height']);nt.links.new(b.outputs['Normal'],p.inputs['Normal'])
    elif metal>.5:
        t=nt.nodes.new('ShaderNodeTexNoise');t.inputs['Scale'].default_value=220
        b=nt.nodes.new('ShaderNodeBump');b.inputs['Strength'].default_value=.11;b.inputs['Distance'].default_value=.000055
        nt.links.new(t.outputs['Fac'],b.inputs['Height']);nt.links.new(b.outputs['Normal'],p.inputs['Normal'])
    MATS[name]=m
    return m

steel=mat('Aluminium_gebuerstet',(.40,.43,.44),.83,.32)
steel2=mat('Stahl_poliert',(.61,.65,.67),.92,.20)
darksteel=mat('Greifbacken_Stahl',(.25,.28,.28),.75,.39)
black=mat('Kunststoff_schwarz',(.014,.019,.022),.05,.32)
rubber=mat('Gummi_und_Schrauben',(.009,.012,.014),.2,.43)
yellow=mat('Werkzeughalter_Gelb',(.82,.48,.001),.02,.37)
blue=mat('Pneumatik_Blau',(.001,.12,.58),.02,.25)
brass=mat('Sinterbronze',(.43,.29,.12),.76,.46)
dust=mat('Moertel_Staub',(.69,.66,.58),0,.92)
wisp=mat('Feiner_fallender_Staub',(.75,.72,.65),0,1,alpha=.17)
mortars=[mat(f'Moertel_Kalk_{i}',(.39+i*.016,.38+i*.016,.33+i*.015),0,.96) for i in range(5)]
bricks=[mat(f'Altziegel_{i:02d}',(.52+i%4*.025,.23,.15),0,.91,ROOT/'Texturen'/f'Ziegel_{i:02d}.jpg',ROOT/'Texturen'/f'Ziegel_{i:02d}_Relief.jpg') for i in range(10)]

def finish(o,name,material,layer,bevel=0,smooth=False,group=''):
    o.name=name
    if material:o.data.materials.append(material)
    o['layer']=layer;o['group']=group
    if bevel:
        mod=o.modifiers.new('Kantenfasen','BEVEL');mod.width=bevel*S;mod.segments=3
    if smooth:
        for p in o.data.polygons:p.use_smooth=True
    EXPORT.append(o)
    return o

def mesh(name,verts,faces,material,layer,uv=None,bevel=0,smooth=False,group=''):
    me=bpy.data.meshes.new(name)
    me.from_pydata([tuple(vec(v)) for v in verts],[],faces);me.update()
    o=bpy.data.objects.new(name,me);scene.collection.objects.link(o)
    if uv:
        u=me.uv_layers.new(name='UVMap')
        for poly,coords in zip(me.polygons,uv):
            for li,co in zip(poly.loop_indices,coords):u.data[li].uv=co
    return finish(o,name,material,layer,bevel,smooth,group)

def box(name,center,dims,material,layer,bevel=1,rotation=None,group=''):
    bpy.ops.mesh.primitive_cube_add(size=1,location=vec(center))
    o=bpy.context.object;o.scale=vec(dims)
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    if rotation:o.rotation_euler=rotation
    return finish(o,name,material,layer,bevel,False,group)

def cyl(name,a,b,r,material,layer,bevel=.6,vertices=64,group=''):
    a,b=vec(a),vec(b);d=b-a
    bpy.ops.mesh.primitive_cylinder_add(vertices=vertices,radius=r*S,depth=d.length,location=(a+b)/2)
    o=bpy.context.object;o.rotation_euler=d.to_track_quat('Z','Y').to_euler()
    return finish(o,name,material,layer,min(bevel,d.length/S*.22,r*.25),True,group)

def sphere(name,p,r,material,layer):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=16,ring_count=8,radius=r*S,location=vec(p))
    return finish(bpy.context.object,name,material,layer,0,True)

def tube(name,points,r,material,layer,group=''):
    cu=bpy.data.curves.new(name,'CURVE');cu.dimensions='3D';cu.resolution_u=18
    cu.bevel_depth=r*S;cu.bevel_resolution=4;cu.use_fill_caps=True
    sp=cu.splines.new('BEZIER');sp.bezier_points.add(len(points)-1)
    for bp,p in zip(sp.bezier_points,points):bp.co=vec(p);bp.handle_left_type='AUTO';bp.handle_right_type='AUTO'
    o=bpy.data.objects.new(name,cu);scene.collection.objects.link(o)
    cu.materials.append(material);o['layer']=layer;o['group']=group;EXPORT.append(o)
    return o

def transform(p,center,ang):
    x,y,z=p;c=math.cos(ang);s=math.sin(ang)
    return (center[0]+c*x-s*y,center[1]+s*x+c*y,center[2]+z)

R=820
def arc(th,z=0,rad=R):return (rad*math.sin(th),R-rad*math.cos(th),z)

def brick(name,center,ang,seed,hero=False):
    rng=random.Random(seed)
    dims=(235,113,70);sub=(30,16,10);bev=4.5
    verts=[];faces=[];uv=[];cache={}
    # Six gridded faces of a rounded, weathered solid brick.
    specs=[(0,-1,1,2),(0,1,1,2),(1,-1,0,2),(1,1,0,2),(2,-1,0,1),(2,1,0,1)]
    for fi,(axis,sign,au,av) in enumerate(specs):
        nu,nv=sub[au],sub[av];ids={}
        for j in range(nv+1):
            for i in range(nu+1):
                g=[0,0,0];g[axis]=sign*sub[axis];g[au]=2*i-sub[au];g[av]=2*j-sub[av]
                key=tuple(g)
                if key not in cache:
                    p=Vector([g[k]/sub[k]*dims[k]/2 for k in range(3)])
                    inn=Vector([max(-dims[k]/2+bev,min(dims[k]/2-bev,p[k])) for k in range(3)])
                    dv=p-inn;normal=dv.normalized();p=inn+normal*bev
                    n=noise(Vector((p.x*.027+seed,p.y*.031,p.z*.035)))
                    n2=noise(Vector((p.x*.16,p.y*.13+seed,p.z*.17)))
                    p+=normal*((n-.5)*2.8+(n2-.5)*1.5)
                    if hero:
                        # Small tilt of the extracted brick, shared by the tool.
                        p=Matrix.Rotation(math.radians(-4),3,'Y')@p
                    cache[key]=len(verts);verts.append(transform(p,center,ang))
                ids[i,j]=cache[key]
        for j in range(nv):
            for i in range(nu):
                q=[ids[i,j],ids[i+1,j],ids[i+1,j+1],ids[i,j+1]]
                # Ensure outward face winding for all six box sides.
                desired=Vector((sign if axis==0 else 0,sign if axis==1 else 0,sign if axis==2 else 0))
                pa,pb,pc=[Vector(verts[k]) for k in q[:3]]
                target=Matrix.Rotation(ang,3,'Z')@desired
                coords=[(i/nu,j/nv),((i+1)/nu,j/nv),((i+1)/nu,(j+1)/nv),(i/nu,(j+1)/nv)]
                if (pb-pa).cross(pc-pa).dot(target)<0:q.reverse();coords.reverse()
                faces.append(q)
                # Texture atlas is stored top to bottom in the image.
                uv.append([((fi%3+(u*.994+.003))/3,(1-fi//3+(v*.994+.003))/2) for u,v in coords])
    return mesh(name,verts,faces,bricks[seed%10],'01_Wand::Entnommener_Ziegel' if hero else '01_Wand::Ziegel',uv=uv,group=name)

TH0=.06
STEP=247/R
angles=[TH0+i*STEP for i in range(-3,4)]
for row in range(4):
    aa=[a+(STEP/2 if row%2==0 else 0) for a in angles]
    for i,ang in enumerate(aa):
        if row==3 and i==3:continue
        p=arc(ang,row*82+35)
        brick(f'Ziegel_Lage_{row+1:02d}_{i+1:02d}',p,ang,37+row*11+i)

# Rough continuous lime mortar beds with radial joints between the individual bricks.
def mortar_ring(row):
    lo=angles[0]-STEP*.51+(STEP/2 if row%2==0 else 0)
    hi=angles[-1]+STEP*.51+(STEP/2 if row%2==0 else 0)
    nv,nu=10,180;verts=[];faces=[]
    # closed top/bottom faces of the ring strip, with a noisy outer edge
    z=row*82-7
    for side in range(2):
        for j in range(nv+1):
            for i in range(nu+1):
                th=lo+(hi-lo)*i/nu
                rad=R-54+j/nv*108
                n=noise(Vector((th*15+row,j*.4,side*3)))
                zz=z+(-6 if side==0 else 7)+(n-.5)*4
                verts.append(arc(th,zz,rad+(n-.5)*2))
    layern=(nv+1)*(nu+1)
    for side in range(2):
        off=side*layern
        for j in range(nv):
            for i in range(nu):
                a=off+j*(nu+1)+i
                f=[a,a+1,a+nu+2,a+nu+1]
                if side==0:f.reverse()
                faces.append(f)
    for j in range(nv):
        a=j*(nu+1);b=(j+1)*(nu+1);faces.append([a,b,b+layern,a+layern])
        a=j*(nu+1)+nu;b=(j+1)*(nu+1)+nu;faces.append([a,a+layern,b+layern,b])
    for i in range(nu):
        faces.append([i,i+layern,i+layern+1,i+1])
        a=nv*(nu+1)+i;faces.append([a,a+1,a+1+layern,a+layern])
    mesh(f'Moertel_Lagerfuge_{row+1:02d}',verts,faces,mortars[row%5],'01_Wand::Moertelfugen',smooth=True)

for row in range(4):
    mortar_ring(row)
    aa=[a+(STEP/2 if row%2==0 else 0) for a in angles]
    for i in range(6):
        if row==3 and i in (2,3):continue
        a,b=aa[i:i+2]
        # The trapezoid follows the actual splayed ends of the rectangular bricks.
        corners=[]
        for z in [row*82-1,row*82+71]:
            for th,x,y in [(a,118,-54),(b,-118,-54),(b,-118,54),(a,118,54)]:
                corners.append(transform((x,y,z),arc(th),th))
        f=[[0,3,2,1],[4,5,6,7],[0,1,5,4],[1,2,6,5],[2,3,7,6],[3,0,4,7]]
        ob=mesh(f'Moertel_Stossfuge_{row+1}_{i+1}',corners,f,mortars[(row+i)%5],'01_Wand::Moertelfugen')
        sub=ob.modifiers.new('Koernige_Moerteloberflaeche','SUBSURF');sub.subdivision_type='SIMPLE';sub.levels=3
        tex=bpy.data.textures.get('Kalkmoertel_Rauhigkeit') or bpy.data.textures.new('Kalkmoertel_Rauhigkeit',type='CLOUDS')
        tex.noise_scale=.009;tex.noise_depth=2
        dis=ob.modifiers.new('Ausgebrochene_Fugenkanten','DISPLACE');dis.texture=tex;dis.texture_coords='GLOBAL';dis.strength=.003;dis.mid_level=.5

# Thin irregular mortar flakes remain on the top of the wall and on the lifted brick.
def flake(name,c,ang,l,w,thickness,material,layer):
    n=9;v=[]
    rr=[random.uniform(.75,1.08) for _ in range(n)]
    zz=[random.uniform(-.25,.25) for _ in range(n)]
    for z in [0,thickness]:
        for i in range(n):
            t=i*2*math.pi/n
            v.append(transform((math.cos(t)*l/2*rr[i],math.sin(t)*w/2*rr[i],z+zz[i]),c,ang))
    f=[list(reversed(range(n))),list(range(n,n*2))]+[[i,(i+1)%n,(i+1)%n+n,i+n] for i in range(n)]
    return mesh(name,v,f,material,layer,bevel=min(.3,thickness*.20))

for i,ang in enumerate(angles):
    if i==3:continue
    for j in range(5):
        p=transform((random.uniform(-105,105),random.uniform(-44,44),317+random.uniform(-2,1)),arc(ang),ang)
        flake(f'Moertelscholle_{i}_{j}',p,ang,random.uniform(15,42),random.uniform(10,30),random.uniform(.6,2),random.choice(mortars),'01_Wand::Moertelreste')

hero_center=Vector(arc(TH0,246+35+135))+Vector((0,-38,0))
brick('Ziegel_entnommen',hero_center,TH0,81,True)
for j in range(9):
    local=(random.uniform(-107,107),random.uniform(-47,47),35+random.uniform(.3,1.5))
    p=transform(local,hero_center,TH0)
    flake(f'Moertel_auf_entnommenem_Ziegel_{j:02d}',p,TH0,random.uniform(17,40),random.uniform(12,27),random.uniform(.6,1.8),random.choice(mortars),'01_Wand::Moertelreste')

# Tool reference frame: x along the brick, y across the wall, z up.
O=hero_center+Vector((54,0,108))
rot=Matrix.Rotation(TH0,3,'Z')@Matrix.Rotation(math.radians(17),3,'Y')
def T(p):return tuple(O+rot@Vector(p))
def tb(name,c,d,ma,lay='02_Roboter::Greifer',bev=1):
    o=box(name,T(c),d,ma,lay,bev)
    o.rotation_euler=rot.to_euler();return o
def tc(name,a,b,r,ma,lay='02_Roboter::Beschlaege',bev=.6,verts=64):return cyl(name,T(a),T(b),r,ma,lay,bev,verts)

# Pair of stepped jaw plates reaching down around the sides of the brick.
profile=[(-38,-10),(37,-10),(37,-45),(28,-45),(28,-132),(-34,-132),(-34,-53),(-44,-53),(-44,-26),(-38,-26)]
for side in [-1,1]:
    y=side*65
    vs=[T((x,y+dy,z)) for dy in [-9,9] for x,z in profile]
    n=len(profile);fs=[list(reversed(range(n))),list(range(n,2*n))]+[[i,(i+1)%n,(i+1)%n+n,i+n] for i in range(n)]
    mesh(f'Greifbacke_{"vorn" if side<0 else "hinten"}',vs,fs,darksteel,'02_Roboter::Greifbacken',bevel=2)
    tb(f'Greifbelag_{side}',(0,y-side*10,-103),(49,5,56),rubber,'02_Roboter::Greifbacken',1)
    for x,z in [(17,-31),(-21,-47)]:
        tc(f'Backenschraube_{side}_{x}',(x,y-side*12,z),(x,y+side*12,z),4.6,rubber,verts=24)

tb('Greifer_Quertraeger',(-35,0,-12),(159,132,28),steel,'02_Roboter::Greifer',2)
for side in [-1,1]:
    tb(f'Schlittenfuehrung_{side}',(0,side*42,-29),(68,36,13),steel2,'02_Roboter::Greifer',1)
    tc(f'Fuehrungsstange_{side}',(-33,side*38,-10),(34,side*38,-10),5.5,steel2)

# Yellow adapter below the wrist, with a trapezoid nose and a machined front plate.
tb('Gelber_Werkzeugadapter',(0,0,41),(125,112,65),yellow,'02_Roboter::Werkzeughalter',4)
tb('Gelbe_Deckplatte',(0,0,77),(137,124,11),yellow,'02_Roboter::Werkzeughalter',1.8)
tb('Aluminium_Grundplatte',(-4,-7,0),(114,115,13),steel,'02_Roboter::Werkzeughalter',1.5)
tb('Frontplatte_Greifer',(-113,-69,12),(76,17,104),steel,'02_Roboter::Greifer',1.5)
for x in [-141,-85]:
    for z in [-28,51]:
        tc(f'Senkschraube_Platte_{x}_{z}',(x,-78.3,z),(x,-79.2,z),5.2,rubber,verts=32)
        tc(f'Innensechskant_{x}_{z}',(x,-79.4,z),(x,-79.7,z),2,black,verts=6)
tb('Typenschild',(-113,-78.1,13),(23,.5,39),steel2,'02_Roboter::Beschlaege',.2)
for i in range(8):
    tb(f'Gravur_Typenschild_{i}',(-113,-78.6,26-i*3.1),(random.uniform(10,19),.16,.5),darksteel,'02_Roboter::Beschlaege',0)

# Sideways spindle/drill attachment, including grooves and a helical drill bit.
spindlerot=Matrix.Rotation(math.radians(25),3,'Y')
def SP(p):return tuple(Vector((-70,-43,27))+spindlerot@(Vector(p)-Vector((0,-43,27))))
def ST(p):return T(SP(p))
def sc(name,a,b,r,ma):return cyl(name,ST(a),ST(b),r,ma,'02_Roboter::Bohrer',.6,64)
for name,a,b,r,ma in [
    ('Spindel_Lagerkoerper',(-137,-43,27),(-78,-43,27),25,steel),
    ('Spindel_Ring_1',(-142,-43,27),(-136,-43,27),25.7,steel2),
    ('Spindel_Ring_2',(-116,-43,27),(-113,-43,27),25.7,steel2),
    ('Bohrfutter_schwarz',(-177,-43,27),(-141,-43,27),20,black),
    ('Bohrfutter_Stahlspitze',(-188,-43,27),(-176,-43,27),10.5,steel2),
    ('Pneumatikzylinder',(-4,-43,27),(65,-43,27),23.5,steel),
    ('Bronze_Schalldaempfer',(65,-43,27),(72,-43,27),24.5,brass),
    ('Schlauchstutzen',(72,-43,27),(99,-43,27),11,steel2),
    ('Schlauchkupplung',(99,-43,27),(112,-43,27),13,black)]:sc(name,a,b,r,ma)
for x in [-173,-167,-160,-154]:sc(f'Bohrfutter_Riffelung_{x}',(x,-43,27),(x+1.6,-43,27),20.4,darksteel)
for x in [5,17,31,45,58]:sc(f'Zylindernut_{x}',(x,-43,27),(x+1,-43,27),23.7,steel2)
sc('Bohrerschaft',(-210,-43,27),(-186,-43,27),4.2,steel2)
vv=[];ff=[];ns=148;nc=20
for i in range(ns+1):
    t=i/ns;x=-210-139*t
    taper=min(1,(1-t)*16+.04)
    for j in range(nc):
        phi=2*math.pi*j/nc+t*math.pi*17
        rad=(3.05+1.15*math.cos(2*(2*math.pi*j/nc)))*taper
        vv.append(ST((x,-43+rad*math.cos(phi),27+rad*math.sin(phi))))
for i in range(ns):
    for j in range(nc):
        a=i*nc+j;b=i*nc+(j+1)%nc
        ff.append([a,b,b+nc,a+nc])
ff.extend([list(reversed(range(nc))),list(range(ns*nc,(ns+1)*nc))])
mesh('Spiralbohrer_mit_zwei_Schneiden',vv,ff,steel2,'02_Roboter::Bohrer',smooth=True)

# Silver/black robot wrist, inclined as in the photo; only the visible section is modeled.
axis=Vector((-.015,.015,1)).normalized()
base=Vector((0,0,83))
def W(z):return tuple(base+axis*z)
for name,z0,z1,r,ma in [
    ('Handgelenk_Anschlussflansch',0,12,65,steel2),
    ('Handgelenk_Alu_unten',12,28,67,steel),
    ('Handgelenk_schwarzer_Mittelring',28,103,69,black),
    ('Handgelenk_Alu_oben',103,230,70,steel),
    ('Handgelenk_Abschlussring',230,254,70.5,black),
    ('Roboterarm_Fortsetzung',254,372,65,steel),
    ('Roboterarm_oberer_Ring',372,387,66,black)]:tc(name,W(z0),W(z1),r,ma,'02_Roboter::Handgelenk',1.2,96)
for z in [12,28,103,230,254,372]:tc(f'Handgelenk_Sickenring_{z}',W(z),W(z+1.8),69.7,darksteel,'02_Roboter::Handgelenk',.25,96)
for z in [65,170]:
    p=Vector(W(z));
    tc(f'Handgelenk_Anschluss_{z}',tuple(p+Vector((-5,-66,0))),tuple(p+Vector((-5,-73,0))),9,steel2)
    tc(f'Handgelenk_Anschluss_kern_{z}',tuple(p+Vector((-5,-73.5,0))),tuple(p+Vector((-5,-75,0))),5.4,rubber)
for z in [42,88]:
    p=Vector(W(z));tb(f'Seitlicher_Sensor_{z}',tuple(p+Vector((-64,-12,0))),(18,26,22),black,'02_Roboter::Beschlaege',3)
    tc(f'Sensor_Schraube_{z}',tuple(p+Vector((-72,-25,0))),tuple(p+Vector((-73,-27,0))),4,steel2)

# Bright blue compressed air lines and black control cable.
bluepaths=[
    [SP((112,-43,27)),(162,-75,-9),(268,-75,25),(314,-30,107),(322,9,152)],
    [(54,37,44),(102,2,-8),(145,-37,-113),(214,-49,-136),(289,-10,-48),(322,9,152)],
    [(43,45,-8),(111,40,-41),(232,36,2),(301,23,91)]]
for i,path in enumerate(bluepaths):tube(f'Pneumatikleitung_blau_{i+1}',[T(p) for p in path],4.7 if i<2 else 3.5,blue,'02_Roboter::Pneumatik')
tube('Steuerkabel_schwarz',[T(p) for p in [(59,40,44),(93,32,16),(115,12,-95),(166,-2,-124),(251,3,-76),(313,23,130)]],3.1,black,'02_Roboter::Kabel')
tb('Kabelstecker',(66,39,48),(24,17,19),black,'02_Roboter::Beschlaege',2)

# Segmented flexible protective hose. Radius modulation creates the actual ribs.
def catmull(points,n):
    pts=[Vector(p) for p in points];out=[]
    for k in range(len(pts)-1):
        a=pts[max(0,k-1)];b=pts[k];c=pts[k+1];d=pts[min(len(pts)-1,k+2)]
        for j in range(n):
            t=j/n;out.append(.5*((2*b)+(-a+c)*t+(2*a-5*b+4*c-d)*t*t+(-a+3*b-3*c+d)*t*t*t))
    out.append(pts[-1]);return out
path=catmull([(322,9,152),(345,37,215),(328,54,300),(292,69,400),(261,76,498)],45)
v=[];f=[];dist=0;last=path[0]
for i,p in enumerate(path):
    dist+=(p-last).length;last=p
    tangent=(path[min(i+1,len(path)-1)]-path[max(0,i-1)]).normalized()
    u=tangent.cross(Vector((0,1,0))).normalized();w=tangent.cross(u).normalized()
    rr=8.5+1.7*max(0,math.cos(dist/11*2*math.pi))**3
    for j in range(24):v.append(T(p+rr*(math.cos(j*2*math.pi/24)*u+math.sin(j*2*math.pi/24)*w)))
for i in range(len(path)-1):
    for j in range(24):
        a=i*24+j;b=i*24+(j+1)%24;f.append([a,b,b+24,a+24])
f.extend([list(reversed(range(24))),list(range((len(path)-1)*24,len(path)*24))])
mesh('Gerippter_Kabelschutzschlauch',v,f,black,'02_Roboter::Kabel',smooth=True)
for i in [3,20,40,60,80,100,120,140,160]:
    if i<len(path):
        p=path[i];tc(f'Blaue_Schlauchmarkierung_{i}',tuple(p),tuple(p+(path[min(i+1,len(path)-1)]-p).normalized()*1.1),10.2,blue,'02_Roboter::Kabel',.1,32)

# Dust grains are real small mesh tetrahedra, merged by stream for easy layer control.
for stream,(xx,yy,n) in enumerate([(-78,-49,560),(107,-39,1100),(47,47,360)]):
    verts=[];faces=[]
    for j in range(n):
        fall=random.random()**.7*270
        p=hero_center+Vector((xx+random.gauss(0,2+fall*.019),yy+random.gauss(0,2+fall*.009),28-fall))
        rad=random.uniform(.25,1.1)*(1-.3*fall/270)
        k=len(verts)
        verts.extend([tuple(p+Vector(a)*rad) for a in [(1,0,-.4),(-.5,.87,-.4),(-.5,-.87,-.4),(0,0,1.1)]])
        faces.extend([[k,k+2,k+1],[k,k+1,k+3],[k+1,k+2,k+3],[k+2,k,k+3]])
    mesh(f'Fallender_Moertelstaub_{stream+1}',verts,faces,dust,'03_Staub::Partikel')
    # A few fine translucent strands beneath the brick.
    for j in range(3):
        pp=[tuple(hero_center+Vector((xx+random.uniform(-3,3),yy-1,20-t))) for t in [0,40,105,185,245]]
        tube(f'Staubfaden_{stream}_{j}',pp,random.uniform(.5,1.4),wisp,'03_Staub::Staubschleier')

# Lighting and camera are excluded from geometry export.
scene.world.color=(.5,.5,.5)
world=scene.world;world.use_nodes=True
world.node_tree.nodes.get('Background').inputs['Color'].default_value=(.43,.47,.52,1)
world.node_tree.nodes.get('Background').inputs['Strength'].default_value=.4
def area(name,pos,target,power,size):
    d=bpy.data.lights.new(name,'AREA');d.energy=power;d.shape='DISK';d.size=size
    o=bpy.data.objects.new(name,d);scene.collection.objects.link(o);o.location=vec(pos)
    o.rotation_euler=(vec(target)-o.location).to_track_quat('-Z','Y').to_euler()
area('Grosses_Studiolicht_links',(-1300,-1500,2200),(50,0,470),85,1.5)
area('Weiche_Aufhellung_rechts',(1400,-200,1500),(0,0,450),32,1.4)
area('Konturlicht_hinten',(-300,1400,1600),(50,0,550),55,1.2)

back=mat('Studio_Hintergrund',(.43,.46,.49),0,.9)
floor=box('Studio_Boden',(0,0,-24),(10000,10000,30),back,'99_Studio',0)
EXPORT.remove(floor)
floor.hide_render=True

def camera(name,pos,target,lens=62,ortho=None):
    d=bpy.data.cameras.new(name);o=bpy.data.objects.new(name,d);scene.collection.objects.link(o)
    o.location=vec(pos);o.rotation_euler=(vec(target)-o.location).to_track_quat('-Z','Y').to_euler()
    d.lens=lens;d.clip_start=.01;d.clip_end=100
    if ortho:d.type='ORTHO';d.ortho_scale=ortho*S
    return o

cam=camera('Referenzperspektive',(-650,-1500,1140),(70,0,396),90)
overall=camera('Gesamtansicht',(1250,-2250,1550),(10,100,460),52)
scene.camera=cam
scene.render.engine='CYCLES'
scene.cycles.samples=48
scene.cycles.use_denoising=True
try:
    cp=bpy.context.preferences.addons['cycles'].preferences
    cp.compute_device_type='OPTIX';cp.get_devices()
    gpu=False
    for device in cp.devices:
        device.use=device.type!='CPU';gpu|=device.use
    if gpu:scene.cycles.device='GPU'
    print('CYCLES_DEVICES',[(d.name,d.type,d.use) for d in cp.devices],flush=True)
except Exception as e:print('CPU rendering',e,flush=True)
scene.render.resolution_x=1400;scene.render.resolution_y=1400;scene.render.resolution_percentage=100
scene.render.image_settings.file_format='PNG'
scene.view_settings.view_transform='AgX'
scene.render.film_transparent=False
scene.render.image_settings.color_mode='RGB'

def export():
    deps=bpy.context.evaluated_depsgraph_get();records=[]
    for o in EXPORT:
        ev=o.evaluated_get(deps);me=ev.to_mesh(preserve_all_data_layers=True,depsgraph=deps)
        if not me:continue
        # Duplicate only UV seams: shared mesh points preserve a closed topology after Rhino welding.
        uv=me.uv_layers.active
        pts=[];uvs=[];faces=[];inds={}
        me.calc_loop_triangles()
        for p in me.loop_triangles:
            face=[]
            for li in p.loops:
                vi=me.loops[li].vertex_index
                tex=tuple(uv.data[li].uv) if uv else (0.,0.)
                key=(vi,round(tex[0],6),round(tex[1],6))
                if key not in inds:
                    inds[key]=len(pts)
                    pts.append([round(c/S,5) for c in (o.matrix_world@me.vertices[vi].co)])
                    uvs.append([round(c,7) for c in tex])
                face.append(inds[key])
            # Rhino supports triangles/quads only; fan triangulate ngons.
            if len(face)<=4:faces.append(face)
            else:faces.extend([[face[0],face[i],face[i+1]] for i in range(1,len(face)-1)])
        ma=o.data.materials[0]
        records.append(dict(name=o.name,layer=o.get('layer','Sonstiges'),group=o.get('group',''),material=ma.name,vertices=pts,faces=faces,uv=uvs))
        ev.to_mesh_clear()
    materials=[]
    for name,m in MATS.items():
        materials.append(dict(name=name,color=list(m.diffuse_color),metal=m['metal'],rough=m['rough'],alpha=m['alpha'],texture=m.get('texture',''),bump=m.get('bump','')))
    cameras=[]
    for c in [cam,overall]:
        cameras.append(dict(name=c.name,position=list(c.location/S),direction=list(c.rotation_euler.to_matrix()@Vector((0,0,-1))),up=list(c.rotation_euler.to_matrix()@Vector((0,1,0))),lens=c.data.lens,target=list(Vector((70,0,396)) if c==cam else Vector((10,100,460)))))
    (ROOT/'scene_geometry.json').write_text(json.dumps(dict(objects=records,materials=materials,cameras=cameras),separators=(',',':')),encoding='utf8')
    print('EXPORTED',len(records),'objects',sum(len(x['faces']) for x in records),'faces',flush=True)

export()
bpy.ops.wm.save_as_mainfile(filepath=str(ROOT/'Szene_Arbeitsmodell.blend'))
scene.render.filepath=str(ROOT/'Vorschau_Referenzperspektive.png')
if '--no-render' not in sys.argv:bpy.ops.render.render(write_still=True)
if '--overview' in sys.argv:
    scene.camera=overall;scene.render.filepath=str(ROOT/'Vorschau_Gesamtansicht.png');bpy.ops.render.render(write_still=True)
print('SCENE_COMPLETE',flush=True)
