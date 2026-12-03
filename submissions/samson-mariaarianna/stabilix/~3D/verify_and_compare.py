"""Independently re-read exported CSV/DXF; optionally compare supplied originals."""
from pathlib import Path
import csv,json,math,zipfile
import ezdxf
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection

ROOT=Path(__file__).resolve().parent
def read(folder):
    ns={int(r['node_id']):(float(r['x_m']),float(r['y_m']),float(r['z_m'])) for r in csv.DictReader((folder/'nodes.csv').open())}
    es=list(csv.DictReader((folder/'members.csv').open()))
    return ns,es
def draw(ax,ns,es,color):
    seg=[[(ns[int(e[k])][0],ns[int(e[k])][2]) for k in ['start_node','end_node']] for e in es]
    ax.add_collection(LineCollection(seg,colors=color,linewidths=.55));ax.autoscale();ax.set_aspect('equal',adjustable='box');ax.axis('off');ax.margins(.03)

reports=[]
cat=list(csv.DictReader((ROOT/'catalogue.csv').open()))
for row in cat:
    folder=ROOT/row['folder'];ns,es=read(folder)
    pairs=[tuple(sorted([int(e['start_node']),int(e['end_node'])])) for e in es]
    assert len(pairs)==len(set(pairs))
    assert all(a in ns and b in ns and math.dist(ns[a],ns[b])>1e-6 for a,b in pairs)
    doc=ezdxf.readfile(folder/'model_3d.dxf');audit=doc.audit();assert not audit.has_errors
    lines=[e for e in doc.modelspace().query('LINE') if e.dxf.layer!='VISUAL_ONLY']
    assert len(lines)==len(es)
    for line,e in zip(lines,es):
        assert np.allclose(line.dxf.start,ns[int(e['start_node'])],atol=1e-6)
        assert np.allclose(line.dxf.end,ns[int(e['end_node'])],atol=1e-6)
    assert doc.header['$INSUNITS']==6
    pts=np.array(list(ns.values()))
    expected={'golden_gate_bridge':1966,'akashi_kaikyo_bridge':3911,'brooklyn_bridge':1053.22,'millau_viaduct':2460,'quebec_bridge':987,'sydney_harbour_bridge':503}
    if row['folder'] in expected:assert abs(np.ptp(pts[:,0])-expected[row['folder']])<1e-4
    if row['folder'] in ['tokyo_tower','eiffel_tower']:assert pts[:,2].max()==(333 if row['folder']=='tokyo_tower' else 330)
    reports.append({'name':row['name'],'csv_dxf_coordinate_match':True,'dxf_audit_errors':0,'units':'m','result':'PASS'})
(ROOT/'export_verification.json').write_text(json.dumps(reports,indent=2))
originals=ROOT.parent/'originals'
if originals.exists():
    for page,subset in enumerate([cat[:6],cat[6:]],1):
        fig,axes=plt.subplots(6,2,figsize=(16,19),facecolor='#fbfcfd',gridspec_kw={'height_ratios':[1,1,1,1,1,1.5] if page==2 else [1]*6})
        for axs,row in zip(axes,subset):
            old=originals/('sydney_harbour_bridge_fem' if row['folder']=='sydney_harbour_bridge' else 'Iconic_Structures_11/'+row['folder'])
            ns,es=read(old);draw(axs[0],ns,es,'#9b9fa6')
            ns,es=read(ROOT/row['folder']);draw(axs[1],ns,es,'#285a72')
            axs[0].set_title(row['name']+' / ORIGINAL',loc='left',fontsize=12,color='#69747e')
            axs[1].set_title(row['name']+' / REFINED',loc='left',fontsize=12,color='#223749')
        fig.suptitle('BEFORE / AFTER — MODEL GEOMETRY',fontsize=23,fontweight='bold',color='#223749',y=.985)
        fig.text(.5,.015,'True-proportion elevations; independent scales. Structural lines only, excluding architectural context.',ha='center',fontsize=11,color='#536778')
        fig.subplots_adjust(top=.95,bottom=.04,hspace=.45,wspace=.13)
        fig.savefig(ROOT/f'before_after_{page}.png',dpi=150);plt.close(fig)
with zipfile.ZipFile(ROOT.parent/'Photo_Refined_12_Iconic_Structural_Models.zip','w',zipfile.ZIP_DEFLATED) as z:
    for p in ROOT.rglob('*'):
        if p.is_file() and '__pycache__' not in str(p):z.write(p,p.relative_to(ROOT.parent))
print('PASS: all 12 CSV/DXF exports agree; DXF audits clean; key dimensions verified.')
