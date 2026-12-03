"""Photo-informed revision. Run python photo_refine.py, then verify_and_compare.py.
No metric reconstruction from photographs is claimed. See photo_sources.json.
"""
import generate_models as c
from pathlib import Path
import math,json,csv,shutil,zipfile
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from PIL import Image

ROOT=Path(__file__).resolve().parent
PHOTOS=ROOT.parent/'Photo_References'
PHOTOS.mkdir(exist_ok=True)
SOURCES=[
('forth_bridge','forthrailbridgeovernorthqueensferry21.jpg','https://www.theforthbridges.org/visit-the-forth-bridges/cruise-visitors/','https://www.theforthbridges.org/media/aqvlw0hj/forthrailbridgeovernorthqueensferry21.jpg?format=webp&quality=90&width=1920','The Forth Bridges / Transport Scotland','Large crossed primary braces, smaller deck-support posts, curved lower compression chord; photo shows one outer arm.'),
('quebec_bridge','rpcq_bien_105319_206515.JPG','https://www.patrimoine-culturel.gouv.qc.ca/detail.do?id=105319&methode=consulter&type=bien','https://www.patrimoine-culturel.gouv.qc.ca/document/rpcq_bien_105319_206515.JPG?id=206515','Quebec cultural heritage register','Lower chords dip to pier bearings. Central suspended span has a rounded top chord; main truss peaks stand over piers.'),
('howrah_bridge','Howrah_Bridge%2C_Kolkota.jpg','https://commons.wikimedia.org/wiki/File:Howrah_Bridge,_Kolkota.jpg','https://upload.wikimedia.org/wikipedia/commons/e/e0/Howrah_Bridge%2C_Kolkota.jpg','Wikimedia Commons; consult file page for author/license','Roadway is below the main lower chord, on hangers. Main side truss has large diagonals and intermediate horizontal ties.'),
('sydney_harbour_bridge','Sydney_Harbour_Bridge_seen_from_the_Kirribilli_Lookout%2C_Bradfield_Park%2C_Kirribilli%2C_NSW_07.jpg','https://destinationhistorypod.com/episodes/harbourbridge','https://images.squarespace-cdn.com/content/v1/5e96b5d3cb31dd25c33d48ae/1595570782417-VZJXJV0PLI5F1TWNE35U/Sydney_Harbour_Bridge_seen_from_the_Kirribilli_Lookout%2C_Bradfield_Park%2C_Kirribilli%2C_NSW_07.jpg','Destination: History; image attribution on source page','Stepped granite pylons, recessed arched openings and a substantial trussed deck are clearly visible. Oblique view does not establish a new arch curve.'),
('hell_gate_bridge','apn.jpg','https://www.alpsroads.net/roads/ny/hell_gate/','https://www.alpsroads.net/roads/ny/hell_gate/apn.jpg','Alps Roads / New York Roads','Deep end arch web, tall masonry portal with arched openings and projecting cornice; overhead railway gantries.'),
('bayonne_bridge','BAYONNE-BRIDGE-ENR-PICTURE.jpg','https://www.enr.com/articles/43816-overseeing-the-engineering-feat-of-raising-a-roadway','https://www.enr.com/ext/resources/Issues/National_Issues/2018/01-Jan/22-Jan/BAYONNE-BRIDGE-ENR-PICTURE.jpg?height=635&t=1516745513&width=1200','Engineering News-Record; source-page credit applies','Construction-era photo shows the raised deck, dense arch web and tall end spandrel framing. Lower old roadway, scaffolding and temporary works are excluded.'),
('golden_gate_bridge','photo-1609521803913-2cf36bae0cc8.jpeg','https://unsplash.com/photos/golden-gate-bridge-san-francisco-california-Mg9452EQsE0','https://images.unsplash.com/photo-1609521803913-2cf36bae0cc8?auto=format&fit=crop&fm=jpg&ixid=M3wxMjA3fDB8MHxwaG90by1wYWdlfHx8fGVufDB8fHx8fA%3D%3D&ixlib=rb-4.1.0&q=60&w=3000','saira / Unsplash','Four deep transverse tower struts above the roadway; tapered tower uprights and short projections above cable saddles.'),
('akashi_kaikyo_bridge','works01_img01.jpg','https://www.kansai.co.jp/kp-stream/insights/1/','https://asset.kansai.co.jp/uploads/kpstream/images/works01_img01.jpg','Kansai Paint / KP Stream','Four large crossed-bracing bays above the roadway, large lower cross-brace, triangulated deep deck and tapering tower legs.'),
('brooklyn_bridge','Walking-across-Brooklyn-Bridge-Roads-and-Destinations.-.jpg','https://www.roadsanddestinations.com/walking-across-brooklyn-bridge/','https://www.roadsanddestinations.com/wp-content/uploads/2024/08/Walking-across-Brooklyn-Bridge-Roads-and-Destinations.-.jpg','Roads and Destinations','Three masonry shafts frame two pointed Gothic openings. Four main cables have a close central pair, plus prominent sloping stays.'),
('millau_viaduct','d-en-bas-003.jpg','https://www.tourisme-aveyron.com/nl/ontdekken/viaduct-van-millau/ontdek-viaduct-van-millau','https://www.tourisme-aveyron.com/sites/default/files/upload/a-voir-a-faire/decouvrir-l-aveyron/sites-a-visiter/viaduc-de-millau/1-viaduc-de-millau-decouvrir/diaporama/d-en-bas-003.jpg','Aveyron Tourism','Concrete pier is tapered and splits into nearly parallel upper shafts with a narrow vertical opening; it is not a wide V. Smooth box deck.'),
('eiffel_tower','35579.jpg','https://www.expedia.it/stories/tour-eiffel-a-parigi-15-cose-da-sapere-tra-dritte-e-curiosita/','https://a.travel-assets.com/findyours-php/viewfinder/images/res40/35000/35579.jpg','Expedia / travel-assets; consult source-page credit','Deep lattice belts below the main platforms, pronounced first-floor arch spandrels, larger shaft bracing bays and a summit pavilion below the antenna.'),
('tokyo_tower','TaroTokyo20110213-TokyoTower-01min.jpg','https://commons.wikimedia.org/wiki/File:TaroTokyo20110213-TokyoTower-01min.jpg','https://upload.wikimedia.org/wikipedia/commons/e/ed/TaroTokyo20110213-TokyoTower-01min.jpg','Wikimedia Commons; consult file page for author/license','Broadly cross-braced lower tower; orange/white bands, boxed main deck and a narrow cylindrical stepped antenna above the top deck.')
]

def refs():
    result=[]
    for slug,filename,page,url,credit,observation in SOURCES:
        target=PHOTOS/(slug+Path(filename).suffix.lower())
        source=Path.home()/'Downloads'/filename
        if source.exists() and not target.exists():shutil.copy2(source,target)
        size=None
        if target.exists():
            with Image.open(target) as im: size=im.size
        result.append(dict(structure=slug,local_file=str(target.name),source_page=page,image_url=url,credit=credit,observed_features=observation,image_size=size,accessed='2026-10-13',method='Downloaded public image and visually inspected; proportions inferred, not calibrated photogrammetry.',rights='Rights remain with original creator; consult source page before redistribution.'))
    (ROOT/'photo_sources.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    (PHOTOS/'photo_sources.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    return result

def compact(m):
    old=m.nodes; supportcoords=[old[i-1] for i in m.supports]
    members=[(old[a-1],old[b-1],g) for a,b,g in m.members]
    m.nodes=[];m.keys={};m.edges=set();m.members=[];m.supports=[]
    for p,q,g in members:m.line(p,q,g)
    for p in supportcoords:
        if p in m.keys:m.support(p)

def crossed(m,p,q,r,s,g):
    # Crosses are deliberately split at a common center joint.
    mid=tuple((np.array(p)+np.array(q)+np.array(r)+np.array(s))/4)
    for v in [p,q,r,s]:m.line(v,mid,g)

def pier_outline(m,cx,cy,z0,z1,w0,w1,d0,d1):
    r=c.ring(cx,cy,z0,w0,d0);s=c.ring(cx,cy,z1,w1,d1)
    m.visual(r+[r[0]]);m.visual(s+[s[0]])
    for p,q in zip(r,s):m.visual([p,q])

def masonry_portal(m,x,y,z0,h,w,d,pointed=False):
    # Context has no artificial FEM stiffness.
    for low,high,scale in [(z0,z0+h*.88,1),(z0+h*.88,z0+h*.92,1.08),(z0+h*.92,z0+h,0.86)]:
        pier_outline(m,x,y,low,high,w*scale,w*scale,d*scale,d*scale)
    for xx in [x-w/2,x+w/2]:
        radius=d*.29;spring=z0+h*.58
        pts=[(xx,y-radius,z0+h*.35),(xx,y-radius,spring)]
        pts += [(xx,y+radius*math.cos(t),spring+radius*math.sin(t)) for t in np.linspace(math.pi,0,13)]
        pts += [(xx,y+radius,z0+h*.35)]
        m.visual(pts)

ORIG_ARCH=c.arch_bridge
def photo_arch(*args,**kwargs):
    m=ORIG_ARCH(*args,**kwargs);name,L,W,deckz=args[:4]
    # Deepen the visible side-deck truss without changing its upper datum.
    if name in ['Sydney Harbour Bridge','Hell Gate Bridge']:
        mapping={p:(p[0],p[1],deckz-7) for p in m.nodes if abs(p[2]-(deckz-4))<1e-5}
        m.nodes=[mapping.get(p,p) for p in m.nodes];compact(m)
        m.context=[]
        if name.startswith('Sydney'):
            for x in [0,L]:
                for y in [-W*.57,W*.57]:masonry_portal(m,x,y,0,89,17,14)
            m.change='Photo revision: deeper side-deck truss and stepped granite pylon outlines with arched recesses; retained the previously referenced main arch envelope.'
        else:
            for x in [0,L]:
                for y in [-W*.54,W*.54]:masonry_portal(m,x,y,0,70,14,15)
                m.visual([(x,-W*.8,67),(x,W*.8,67)])
            for x in np.linspace(0,L,9):
                m.visual([(x,-W/2,deckz),(x,-W/2,deckz+8),(x,W/2,deckz+8),(x,W/2,deckz)])
            m.change='Photo revision: deep deck truss, stepped masonry portal outlines, arched recesses and railway electrification gantries (visual-only).'
    else:
        # Short counter-diagonals enrich the end spandrel framing visible in the photo.
        xs=sorted({p[0] for p in m.nodes});ribys=[-W*.38,W*.38]
        for y in ribys:
            for x0,x1 in zip(xs,xs[1:]):
                q=(x0+x1)/(2*L)
                if q<.2 or q>.8:
                    z0=6+(91-6)*4*x0/L*(1-x0/L);z1=6+(91-6)*4*x1/L*(1-x1/L)
                    if max(z0,z1)<deckz:
                        m.line((x0,y,z0),(x1,y,deckz),'SPANDREL_DIAGONAL')
        m.change='Photo revision: braced end spandrels and clearer arch/deck hierarchy in the raised-roadway configuration. Temporary construction scaffold and the old lower roadway are excluded.'
    return m

def photo_cantilever(name,side,main,suspended,W,H,change,urls,facts,forth=False):
    m=c.Model(name,change,urls,facts,'Photographs guide member hierarchy and chord silhouette. Chord ordinates, secondary panels, pier widths and deck datum remain estimated; no as-built joint/release data.')
    if forth:
        centers=[side,side+main,side+2*main]; end=2*side+2*main;deckz=50
        controls=[(0,deckz+6,deckz-4)]
        for k,t in enumerate(centers):
            controls.extend([(t-36,deckz+57,7),(t+36,deckz+57,7)])
            if k<2:controls.extend([(t+(main-suspended)/2,deckz+9,deckz-4),(t+(main+suspended)/2,deckz+9,deckz-4)])
        controls.append((end,deckz+6,deckz-4))
        m.change='Photo revision: coarse crossed main braces, finer deck posts, curved lower arms, broad splayed tower feet and four bearing locations at each main tower.'
    elif name=='Quebec Bridge':
        centers=[side,side+main];end=side*2+main;deckz=48
        t1=side+(main-suspended)/2;t2=side+(main+suspended)/2
        controls=[(0,67,45),(side,104,13),(t1,68,45),(t2,68,45),(side+main,104,13),(end,67,45)]
        m.change='Photo revision: lower chords now descend to the main piers, truss peaks reduced relative to the deck, curved suspended-span top chord and differentiated primary/secondary web framing.'
    else:
        centers=[side,side+main];end=side*2+main;deckz=27
        t1=side+(main-suspended)/2;t2=side+(main+suspended)/2
        controls=[(0,48,34),(side,88,34),(t1,54,34),(t2,54,34),(side+main,88,34),(end,48,34)]
        m.change='Photo revision: roadway lowered below the main lower chords, added deck hangers, intermediate truss ties and denser primary web framing; softened the central profile.'
    controls.sort(); primary=[]
    # Larger primary bays avoid giving every thin deck post the same visual importance.
    for a,b in zip(controls,controls[1:]):primary+=c.grid(a[0],b[0],32 if forth else 27)
    primary=sorted(set(primary));xs=sorted(set(primary+[(a+b)/2 for a,b in zip(primary,primary[1:])]))
    def profile(x):
        u=np.interp(x,[v[0] for v in controls],[v[1] for v in controls]);lo=np.interp(x,[v[0] for v in controls],[v[2] for v in controls])
        if forth:
            for a,b in zip(controls,controls[1:]):
                if a[0]<=x<=b[0] and abs(a[2]-b[2])>5:
                    t=(x-a[0])/(b[0]-a[0]);lo+=8*4*t*(1-t)
        elif t1<=x<=t2:
            t=(x-t1)/(t2-t1);u+=(11 if name=='Quebec Bridge' else -2)*4*t*(1-t)
        return lo,u
    c.deck(m,xs,[-W/2,0,W/2],deckz,3)
    ribs=[]
    for sign in [-1,1]:
        lower={};upper={}
        for x in xs:
            lo,up=profile(x);lowy=sign*(W/2+max(0,deckz-lo)*.22) if forth else sign*W/2
            lower[x]=(x,lowy,lo);upper[x]=(x,sign*W/2,up)
            m.line(lower[x],(x,sign*W/2,deckz),'DECK_HANGER' if lo>deckz else 'DECK_POST')
        m.poly([lower[x] for x in xs],'LOWER_CHORD');m.poly([upper[x] for x in xs],'UPPER_CHORD')
        for i,(a,b) in enumerate(zip(primary,primary[1:])):
            mid=(a+b)/2
            if forth:crossed(m,lower[a],upper[a],lower[b],upper[b],'MAIN_DIAGONAL')
            else:
                m.line(lower[a] if i%2==0 else upper[a],upper[b] if i%2==0 else lower[b],'MAIN_DIAGONAL')
                if name!='Howrah Bridge':m.line(lower[a],upper[a],'MAIN_POST')
                m.line(lower[mid],upper[mid],'SECONDARY_POST')
                if name=='Howrah Bridge':
                    pa=tuple((np.array(lower[a])+np.array(upper[a]))/2);pb=tuple((np.array(lower[b])+np.array(upper[b]))/2)
                    m.line(lower[a],pa,'WEB_TIE');m.line(pa,upper[a],'WEB_TIE');m.line(lower[b],pb,'WEB_TIE');m.line(pb,upper[b],'WEB_TIE');m.line(pa,pb,'WEB_TIE')
        if name!='Howrah Bridge':m.line(lower[primary[-1]],upper[primary[-1]],'MAIN_POST')
        if forth:
            for t in centers:
                for x in [t-36,t+36]:
                    p=lower[x];foot=(x,p[1],0);m.line(foot,p,'PIER');m.support(foot)
                    m.line(lower[x],upper[x],'MAIN_TOWER_LEG')
                    pier_outline(m,x,p[1],-3,4,13,10,11,9)
        else:
            for t in centers:
                p=lower[t];foot=(t,p[1],0);m.line(foot,p,'PIER');m.support(foot)
                pier_outline(m,t,p[1],0,10,14,10,12,9)
        m.support(lower[0]);m.support(lower[end]);ribs.append((lower,upper))
    for x in primary:
        m.line(ribs[0][0][x],ribs[1][0][x],'BOTTOM_TRANSVERSE');m.line(ribs[0][1][x],ribs[1][1][x],'TOP_TRANSVERSE')
    for a,b in zip(primary,primary[1:]):m.line(ribs[0][1][a],ribs[1][1][b],'TOP_LATERAL')
    return m

ORIG_SUSP=c.suspension
def photo_suspension(name,L,side,W,top,deckz,depth,sag,change,urls,facts,brooklyn=False):
    # Brooklyn cable pairs are separated more closely near the central masonry pier.
    saddle=top if brooklyn else top-5
    m=ORIG_SUSP(name,L,side,W,saddle,deckz,depth,sag,change,urls,facts,brooklyn)
    m.members=[e for e in m.members if not e[2].startswith('TOWER_')];m.context=[]
    if brooklyn:
        # Move the two inner cables and associated deck longitudinal lines inward.
        m.nodes=[(x,math.copysign(2,y) if abs(abs(y)-W/6)<1e-4 else y,z) for x,y,z in m.nodes]
        compact(m)
        for x in [0,L]:
            for y in [-W/2,0,W/2]:
                m.poly([(x,y,z) for z in [0,deckz,top-6,top]],'MASONRY_EQUIVALENT');m.support((x,y,0))
            # Shared top transom and base; no artificial steel portals through the voids.
            m.poly([(x,y,top) for y in [-W/2,-2,0,2,W/2]],'MASONRY_TRANSOM')
            m.poly([(x,y,deckz) for y in [-W/2,-2,0,2,W/2]],'MASONRY_DECK_CONNECTION')
            for xx in [x-6,x+6]:
                for a,b in [(-W/2+2,-2),(2,W/2-2)]:
                    mid=(a+b)/2;half=(b-a)/2;spring=top-24
                    pts=[(xx,a,deckz),(xx,a,spring)]
                    for t in np.linspace(-1,1,17):pts.append((xx,mid+half*t,spring+12*(1-abs(t)**1.35)))
                    pts.append((xx,b,deckz));m.visual(pts)
            for y in [-W/2,0,W/2]:pier_outline(m,x,y,0,top,12,10,5,4)
            pier_outline(m,x,0,top-5,top+1,14,14,W+5,W+5)
        m.change='Photo revision: three masonry pier centerlines and twin Gothic openings replace generic four-legged portals; inner main-cable pair moved toward the central pier; masonry cornice outlines added.'
    else:
        for x in [0,L]:
            if name.startswith('Golden'):
                levels=[0,deckz,deckz+30,deckz+78,deckz+115,top-11,saddle,top]
            else:levels=[0,deckz]+list(np.linspace(deckz+10,top-13,5))+[saddle,top]
            def p(y,z):return (x,y*(1.08-.08*min(saddle,max(0,z))/saddle),z)
            for y in [-W/2,W/2]:
                m.poly([p(y,z) for z in levels],'TOWER_LEG');m.support(p(y,0));m.line(p(y,deckz),(x,y,deckz),'TOWER_DECK_BEARING')
                # Tower box outline expresses the silhouette; equivalent centerline remains one member chain.
                for z0,z1 in zip(levels,levels[1:]):
                    for dx,dy in [(-2,-1.8),(2,-1.8),(2,1.8),(-2,1.8)]:
                        a=p(y,z0);b=p(y,z1);m.visual([(a[0]+dx,a[1]+dy,z0),(b[0]+dx,b[1]+dy,z1)])
            if name.startswith('Golden'):
                for z in [deckz+30,deckz+78,deckz+115,top-11]:
                    m.line(p(-W/2,z),p(W/2,z),'TOWER_STRUT')
                    m.visual([(x,-W/2,z-4),(x,W/2,z-4),(x,W/2,z+4),(x,-W/2,z+4),(x,-W/2,z-4)])
                crossed(m,p(-W/2,0),p(W/2,0),p(-W/2,deckz),p(W/2,deckz),'TOWER_DIAGONAL')
            else:
                crosslevels=list(np.linspace(deckz+10,top-13,5))
                for z in crosslevels:m.line(p(-W/2,z),p(W/2,z),'TOWER_TRANSVERSE')
                for z0,z1 in zip(crosslevels,crosslevels[1:]):crossed(m,p(-W/2,z0),p(W/2,z0),p(-W/2,z1),p(W/2,z1),'TOWER_DIAGONAL')
                crossed(m,p(-W/2,0),p(W/2,0),p(-W/2,deckz),p(W/2,deckz),'TOWER_DIAGONAL')
        m.change='Photo revision: '+('four deep tower struts, tapered box-leg outlines and tower extensions above cable saddles.' if name.startswith('Golden') else 'four large tower X-bracing bays, tapered legs, saddle extensions and alternating deck-truss diagonals.')
    # Deep suspension deck uses alternating web directions rather than a repeated slash.
    if name.startswith('Akashi'):
        old=m.nodes;m.members=[e for e in m.members if e[2]!='DECK_WEB']
        xs=sorted({p[0] for p in old if abs(p[2]-deckz)<1e-4})
        for y in [-W/2,W/2]:
            for i,(a,b) in enumerate(zip(xs,xs[1:])):
                m.line((a,y,deckz),(a,y,deckz-depth),'DECK_POST')
                m.line((a,y,deckz if i%2 else deckz-depth),(b,y,deckz-depth if i%2 else deckz),'DECK_DIAGONAL')
            m.line((xs[-1],y,deckz),(xs[-1],y,deckz-depth),'DECK_POST')
    compact(m)
    return m

ORIG_TOWER=c.lattice_tower
def photo_tower(*args,**kwargs):
    m=ORIG_TOWER(*args,**kwargs);name,profile,platforms=args[:3];eiffel=name=='Eiffel Tower'
    # Large exterior braces join existing outer leg nodes, leaving the foot-level opening.
    levels=sorted({p[2] for p in m.nodes if (85 if eiffel else 30)<=p[2]<= (115 if eiffel else 150)})
    selected=levels[::3]+[levels[-1]];selected=sorted(set(selected))
    for z0,z1 in zip(selected,selected[1:]):
        rings=[]
        for z in [z0,z1]:
            w=np.interp(z,*zip(*profile));r=c.ring(0,0,z,w)
            for p in r:
                near=min(m.nodes,key=lambda q:math.dist(p,q))
                if math.dist(p,near)>1e-6:m.line(p,near,'FACE_FRAME_CONNECTION')
            m.poly(r,'FACE_HORIZONTAL',True);rings.append(r)
        for j in range(4):crossed(m,rings[0][j],rings[0][(j+1)%4],rings[1][j],rings[1][(j+1)%4],'MAIN_FACE_BRACE')
    if eiffel:
        # Re-space main shaft diagonals to visibly larger bays.
        m.members=[e for e in m.members if e[2]!='SHAFT_LATTICE']
        zs=sorted({p[2] for p in m.nodes if 115<=p[2]<=300});zs=zs[::2]+[zs[-1]]
        for a,b in zip(zs,zs[1:]):
            ra=c.ring(0,0,a,np.interp(a,*zip(*profile)));rb=c.ring(0,0,b,np.interp(b,*zip(*profile)))
            for j in range(4):crossed(m,ra[j],ra[(j+1)%4],rb[j],rb[(j+1)%4],'SHAFT_LATTICE')
        # Deep lattice fascia under each major deck, added as visual envelope.
        for z,w in [(57,73),(115,42)]:
            lo=c.ring(0,0,z-8,w+5);hi=c.ring(0,0,z,w)
            m.visual(lo+[lo[0]]);m.visual(hi+[hi[0]])
            for j in range(4):
                for t in np.linspace(0,1,13):
                    p=np.array(lo[j])*(1-t)+np.array(lo[(j+1)%4])*t
                    q=np.array(hi[j])*(1-t)+np.array(hi[(j+1)%4])*t
                    m.visual([tuple(p),tuple(q)])
        pier_outline(m,0,0,276,285,14,12,14,12)
        m.change='Photo revision: larger main shaft bracing bays, deep first/second-floor lattice fascia, bracing above the lower opening and a distinct summit pavilion.'
    else:
        # The top antenna is a stepped narrow mast, not the continuation of a broad lattice pyramid.
        m.members=[e for e in m.members if not (m.nodes[e[0]-1][2]>270 or m.nodes[e[1]-1][2]>270)]
        base=(0,0,270)
        for p in c.ring(0,0,270,6):m.line(p,base,'ANTENNA_TRANSITION')
        m.poly([(0,0,z) for z in [270,286,306,324,333]],'ANTENNA_MAST')
        for a,b,r in [(254,270,3.2),(270,286,1.8),(286,306,1.0),(306,324,.65),(324,333,.3)]:
            lower=[(r*math.cos(t),r*math.sin(t),a) for t in np.linspace(0,2*math.pi,13)]
            upper=[(r*math.cos(t),r*math.sin(t),b) for t in np.linspace(0,2*math.pi,13)]
            m.visual(lower);m.visual(upper)
            for p,q in zip(lower,upper):m.visual([p,q])
        pier_outline(m,0,0,145,153,34,34,34,34)
        m.change='Photo revision: substantial lower face X-bracing and horizontal tiers, boxed main observatory, separate stepped antenna mast, and approximate orange/white height bands.'
    compact(m);return m

ORIG_MILLAU=c.millau
def photo_millau():
    m=ORIG_MILLAU();m.members=[e for e in m.members if e[2] not in ['CONCRETE_PIER','SPLIT_PIER','PIER_HEAD']]
    for x,h in zip([204+342*i for i in range(7)],[136,245,221,144,136,112,78]):
        split=-min(90,h*.7);base=(x,0,-h);root=(x,0,split)
        m.line(base,root,'CONCRETE_PIER');m.support(base)
        for dx in [-3.5,3.5]:
            knee=(x+dx,0,split+12);head=(x+dx,0,-4.2)
            m.line(root,knee,'SPLIT_PIER');m.line(knee,head,'SPLIT_PIER');m.line(head,(x,0,0),'PIER_HEAD')
            pier_outline(m,x+dx,0,split+12,-4.2,4,3.5,7,6)
        pier_outline(m,x,0,-h,split,16,11,10,7)
    # Remove exposed external truss diagonals from the box-girder representation.
    m.members=[e for e in m.members if e[2]!='DECK_WEB'];compact(m)
    # Restore top-to-bottom box corner webs at shared floor stations.
    xs=sorted({p[0] for p in m.nodes if p[2]==0})
    for x in xs:
        for y in [-16,16]:m.line((x,y,0),(x,y,-4.2),'BOX_GIRDER_WEB')
    m.change='Photo revision: narrow near-parallel split pier shafts, tapered concrete outlines and a smooth box-girder representation replacing exposed side truss diagonals.'
    compact(m);return m

def style(m,e):
    a,b,g=e;z=(m.nodes[a-1][2]+m.nodes[b-1][2])/2
    if m.name=='Tokyo Tower':
        white=145<=z<=155 or 185<=z<=208 or 238<=z<=257 or 278<=z<=294 or 314<=z<=324
        col='#a7b6bf' if white else '#d85b30'
    elif m.name in ['Golden Gate Bridge','Forth Bridge']:col='#b64c30' if m.name.startswith('Golden') else '#974134'
    elif m.name=='Eiffel Tower':col='#796756'
    else:col=c.color(g)
    width=1.1 if any(k in g for k in ['CHORD','MAIN_','TOWER_LEG','STEEL_PYLON','MASONRY','CONCRETE_PIER']) else .42
    if any(k in g for k in ['CABLE','STAY']):width=.7
    return col,width

ORIG_EXPORT=c.export
def export(m):
    compact(m)
    r=ORIG_EXPORT(m)
    out=ROOT/m.slug
    meta=json.loads((out/'model_metadata.json').read_text())
    meta['photo_reference']=next(v for v in PHOTO_RECORDS if v['structure']==m.slug)
    meta['photo_accuracy']='Qualitative visual interpretation. No camera calibration, bundle adjustment, surveyed control points or pixel-fitting error estimate.'
    (out/'model_metadata.json').write_text(json.dumps(meta,indent=2))
    # Color the DXF entities consistently; line geometry remains unchanged.
    doc=c.ezdxf.readfile(out/'model_3d.dxf')
    elements=[e for e in doc.modelspace().query('LINE') if e.dxf.layer!='VISUAL_ONLY']
    for entity,edge in zip(elements,m.members):
        col,w=style(m,edge);entity.rgb=tuple(int(col[i:i+2],16) for i in [1,3,5])
        entity.dxf.lineweight=25 if w>1 else 9
    doc.saveas(out/'model_3d.dxf')
    # Include a front transverse view for suspension tower details.
    if 'suspension' in m.assumptions.lower() or m.slug in ['golden_gate_bridge','akashi_kaikyo_bridge','brooklyn_bridge']:
        fig,ax=plt.subplots(figsize=(6,9),facecolor='#fbfcfd');sel=[];cols=[];weights=[]
        for e in m.members:
            p,q=[m.nodes[i-1] for i in e[:2]]
            if abs(p[0])<1e-5 and abs(q[0])<1e-5:
                sel.append([(p[1],p[2]),(q[1],q[2])]);col,w=style(m,e);cols.append(col);weights.append(w)
        ax.add_collection(LineCollection(sel,colors=cols,linewidths=weights))
        ctx=[[(p[1],p[2]),(q[1],q[2])] for p,q in m.context if abs(p[0])<8 and abs(q[0])<8]
        ax.add_collection(LineCollection(ctx,colors='#9d8873',linewidths=.65));ax.autoscale();ax.set_aspect('equal');ax.axis('off')
        ax.set_title(m.name+'\nTower transverse view',fontsize=15);fig.savefig(out/'tower_front.png',dpi=160);plt.close(fig)
    return r

PHOTO_RECORDS=[]
if __name__=='__main__':
    PHOTO_RECORDS=refs()
    c.arch_bridge=photo_arch;c.cantilever=photo_cantilever;c.suspension=photo_suspension;c.lattice_tower=photo_tower;c.millau=photo_millau;c.export=export
    c.member_style=style
    c.main()
    note='# Photo-informed revisions\n\n12 downloaded reference photographs were inspected. The preceding Improved_12_Models version is preserved unchanged.\n\n'
    for m in c.MODELS:
        photo=next(v for v in PHOTO_RECORDS if v['structure']==m.slug)
        note+='## '+m.name+'\n\n'+m.change+'\n\nObserved: '+photo['observed_features']+'\n\n[Photo source]('+photo['source_page']+') — '+photo['credit']+'\n\n'
    note+='## Method and limits\n\nManual visual interpretation of photographs, not automated photogrammetry or a surveyed reconstruction. Existing reference spans and heights set scale; other coordinates are estimates. Oblique views do not uniquely determine 3D geometry. Source image captions were not used as dimensional evidence. The Bayonne photo is construction-era: temporary works and the old deck are excluded. Exact member sections, connection rigidity and hidden framing remain unverified.\n\nPhotos are stored in ../Photo_References for local reference and excluded from the distributable model ZIP. Rights remain with their creators. Source URLs and credits are included in photo_sources.json.\n\nRebuild: `python photo_refine.py`, then `python verify_and_compare.py`. The base generator alone creates the earlier geometry, so use photo_refine.py for this revision.\n'
    (ROOT/'PHOTO_REVIEW.md').write_text(note,encoding='utf-8')
    readme=(ROOT/'README.md').read_text(encoding='utf-8').replace('run `python generate_models.py`','run `python photo_refine.py`')
    (ROOT/'README.md').write_text(readme+'\n\nSee PHOTO_REVIEW.md for photograph-based observations and limitations.\n',encoding='utf-8')
    # Photo-to-model review cards. Uncropped source photograph stays in local reference folder.
    for m in c.MODELS:
        photo=next(v for v in PHOTO_RECORDS if v['structure']==m.slug)
        if not (PHOTOS/photo['local_file']).exists():continue
        fig=plt.figure(figsize=(15,9),facecolor='#fbfcfd');gs=fig.add_gridspec(2,2,width_ratios=[1,1.15])
        ax=fig.add_subplot(gs[:,0]);ax.imshow(Image.open(PHOTOS/photo['local_file']));ax.axis('off');ax.set_title('REFERENCE PHOTO',loc='left',fontsize=12,color='#617080')
        ax=fig.add_subplot(gs[0,1]);old=ROOT.parent/'Improved_12_Models'/m.slug
        ns={int(r['node_id']):(float(r['x_m']),float(r['z_m'])) for r in csv.DictReader((old/'nodes.csv').open())}
        es=list(csv.DictReader((old/'members.csv').open()));seg=[[ns[int(e['start_node'])],ns[int(e['end_node'])]] for e in es]
        ax.add_collection(LineCollection(seg,colors='#adb4bc',linewidths=.55));ax.autoscale();ax.set_aspect('equal');ax.axis('off');ax.set_title('PREVIOUS MODEL',loc='left',fontsize=12,color='#617080')
        ax=fig.add_subplot(gs[1,1]);c.elevation(ax,m,False);ax.set_title('PHOTO-INFORMED REVISION',loc='left',fontsize=12,color='#223749')
        fig.suptitle(m.name,fontsize=21,fontweight='bold',color='#223749')
        fig.text(.04,.055,photo['credit'],fontsize=8,color='#647281')
        fig.text(.04,.025,'Photo and model have different viewpoints and scales. Qualitative comparison; not a measured overlay.',fontsize=10,color='#647281')
        fig.subplots_adjust(top=.9,bottom=.11,wspace=.15,hspace=.2);fig.savefig(PHOTOS/(m.slug+'_review.png'),dpi=140);plt.close(fig)
    with zipfile.ZipFile(ROOT.parent/'Photo_Refined_12_Iconic_Structural_Models.zip','w',zipfile.ZIP_DEFLATED) as z:
        for p in ROOT.rglob('*'):
            if p.is_file() and '__pycache__' not in str(p):z.write(p,p.relative_to(ROOT.parent))
