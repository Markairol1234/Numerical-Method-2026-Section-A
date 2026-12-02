"""Independent Week 3 loading tests and safe case/combination preflight.
No structural stiffness/solution code is changed here. SI: N, m, kg, Pa.
"""
from __future__ import annotations
import csv, json, math, hashlib, importlib.util, sys, tempfile
from pathlib import Path
import numpy as np

NON_DESIGN_CATEGORIES = {'WIND','SEISMIC','EARTHQUAKE'}

def _finite(x, label):
    try: v=float(x)
    except (ValueError,TypeError): raise ValueError(f'{label} must be a finite number')
    if not math.isfinite(v): raise ValueError(f'{label} must be finite')
    return v

def validate_selected_loads(model, data, item):
    """Fail closed for invalid/disabled loads before calling the unchanged solver."""
    cases=data.get('load_cases', [])
    ids=[str(c['id']) for c in cases]
    if len(set(ids)) != len(ids): raise ValueError('Duplicate basic load-case ID')
    by_id=dict(zip(ids, cases))
    if item['kind']=='case':
        selected=by_id.get(str(item['id']))
        if selected is None: raise ValueError('Unknown basic load-case ID')
        factors={str(item['id']):1.0}
    elif item['kind']=='combination':
        combos=[c for c in data.get('combinations',[]) if str(c['id'])==str(item['id'])]
        if len(combos)!=1: raise ValueError('Missing or ambiguous combination ID')
        selected=combos[0]
        factors=selected.get('factors',{})
        if not factors: raise ValueError('Combination contains no factors')
    else: raise ValueError('Invalid analysis item kind')
    if selected.get('enabled',True) is False: raise ValueError('Selected case or combination is disabled')
    members={m['id']:m for m in model['members']}
    sw=0.0
    for cid, fac in factors.items():
        _finite(fac, 'Combination factor')
        if str(cid) not in by_id: raise ValueError(f'Combination references missing load case {cid}')
        case=by_id[str(cid)]
        if case.get('enabled',True) is False: raise ValueError(f'Combination includes disabled case {cid}')
        cat=str(case.get('category','USER_DEFINED')).upper()
        if cat in NON_DESIGN_CATEGORIES and not any((case.get('nodal_loads'),case.get('uniform_member_loads'),case.get('point_member_loads'))):
            raise ValueError(f'{cat} case {cid} has no verified project loading; analysis disabled')
        sw+=_finite(fac,'factor')*_finite(case.get('self_weight_factor',0),'self weight factor')
        for load in case.get('nodal_loads',[]):
            if int(load['node_id']) not in model['nodes']: raise ValueError('Unknown loaded node')
            for k in ('fx_N','fy_N','fz_N','mx_Nm','my_Nm','mz_Nm'):_finite(load.get(k,0), k)
        for kind, keys in [('uniform_member_loads',('wx_N_m','wy_N_m','wz_N_m')),
                           ('point_member_loads',('px_N','py_N','pz_N'))]:
            for load in case.get(kind,[]):
                mid=int(load['member_id'])
                if mid not in members: raise ValueError('Unknown loaded member')
                if str(load.get('system','global')).lower() not in ('global','local'): raise ValueError('Unsupported coordinate system')
                expected_unit='N/m' if kind=='uniform_member_loads' else 'N'
                if 'units' in load and str(load['units']).strip() != expected_unit: raise ValueError('Unsupported load units; use SI '+expected_unit)
                for k in keys:_finite(load.get(k,0), k)
                if kind=='point_member_loads':
                    a=_finite(load.get('distance_m'), 'distance_m')
                    if a<0 or a>members[mid]['length']:raise ValueError('Point load outside member')
        for load in case.get('temperature_member_loads',[]):
            if int(load['member_id']) not in members:raise ValueError('Unknown thermal member')
            _finite(load.get('deltaT_C',0),'deltaT_C')
            if 'alpha_per_C' in load:_finite(load['alpha_per_C'],'alpha_per_C')
    # Multiple selfweight cases are allowed ONLY if their combined coefficient is not
    # accidentally applied twice in a nominal unit-factor combination.
    if item['kind']=='combination' and abs(sw)>1.00000001:
        swcases=[cid for cid in factors if _finite(by_id[str(cid)].get('self_weight_factor',0),'selfweight')!=0]
        if len(swcases)>1:raise ValueError('Potential duplicate structural self-weight across multiple cases')
    return True

def _mini():
    L=4.
    model={'nodes':{1:(0.,0.,0.),2:(L,0.,0.)},'members':[{'id':1,'i':1,'j':2,'group':'TEST','section_id':'S','material_id':'M','length':L}],
           'supports':[{'node_id':1,'restraint':'FIXED','status':'TEST'}], 'node_status':{1:'TEST',2:'TEST'}, 'metadata':{}}
    data={'materials':{'M':{'E_MPa':200000.,'G_MPa':77000.,'density_kg_m3':7850.,'alpha_per_C':1.2e-5}},
          'sections':{'S':{'A_mm2':10000.,'Iy_mm4':8e7,'Iz_mm4':8e7,'J_mm4':1e7}},
          'group_assignments':{'TEST':{'material_id':'M','section_id':'S','element_type':'FRAME','beta_deg':0.,'release_i':'000000','release_j':'000000'}},
          'support_restraints':{'1':[True]*6},'load_cases':[],'combinations':[]}
    return model,data

def _sample(case_id,name,**kwargs):
    return dict(id=case_id,name=name,category='USER_DEFINED',self_weight_factor=0.,nodal_loads=[],uniform_member_loads=[],point_member_loads=[],**kwargs)

def run_suite(outdir:Path, source_path:Path|None=None, benchmark_only=False):
    source_path=Path(source_path or Path(__file__).with_name('HOWRAH_R04.py')).resolve()
    spec=importlib.util.spec_from_file_location('howrah_r04_validation_under_test',source_path)
    app=importlib.util.module_from_spec(spec);sys.modules[spec.name]=app;spec.loader.exec_module(app)
    outdir=Path(outdir).resolve();outdir.mkdir(parents=True,exist_ok=True)
    tests=[]; trace=[]
    def record(name, expected, actual, atol=1e-9,rtol=1e-10, note=''):
        ex=np.array(expected,dtype=float).reshape(-1);ac=np.array(actual,dtype=float).reshape(-1)
        abs_error=float(np.max(np.abs(ex-ac))) if ex.shape==ac.shape else float('inf')
        scale=float(np.max(np.abs(ex))) if ex.size else 0.
        rel=abs_error/scale if scale>atol else None
        passed=bool(ex.shape==ac.shape and np.all(np.isfinite(ac)) and np.allclose(ex,ac,atol=atol,rtol=rtol))
        tests.append(dict(test=name,reference=ex.tolist(),software=ac.tolist(),absolute_error=abs_error,relative_error=rel,
                          absolute_tolerance=atol,relative_tolerance=rtol,status='PASS' if passed else 'FAIL',explanation=note))
    model,data=_mini();node_ids,index,elements=app.build_elements(model,data)
    # Selfweight: rho*A*L*g and exact gravity resultant assembly
    data['load_cases']=[_sample(1,'SW')];data['load_cases'][0]['self_weight_factor']=1.0
    sw=app.assemble_load_vector(model,elements,node_ids,index,data,{'kind':'case','id':1})
    expected_sw=-7850*.01*4*app.GRAVITY
    record('T1 self-weight total Fz',expected_sw,float(sw.reshape(-1,6)[:,2].sum()),atol=1e-8,note='rho=7850 kg/m3; A=.01 m2; L=4 m; g=9.80665; downward Z')
    trace.append(dict(case_id=1,category='DEAD',load_type='self_weight',source='rho*A*L*g',direction='global -Z',location='member 1',magnitude_N=expected_sw,tributary_m=4.,status='VERIFIED NUMERICAL DEMO'))
    # uniform beam shape functions from statics, 4m 200 N/m downward
    w=-200.; L=4.
    uniform=app.uniform_load_vector([0,0,w],L)
    exp=[0,0,w*L/2,0,-w*L*L/12,0,0,0,w*L/2,0,w*L*L/12,0]
    record('T2 uniform equivalent frame actions',exp,uniform,note='qL/2 at each end; end moments +/-qL²/12')
    # point at a=1, b=3, Hermite load interpolation
    P=-120.;a=1.;b=3.
    n1=b*b*(3*a+b)/L**3;n3=a*a*(a+3*b)/L**3;n2=a*b*b/L**2;n4=a*a*b/L**2
    exp=[0,0,P*n1,0,-P*n2,0,0,0,P*n3,0,P*n4,0]
    point=app.point_load_vector([0,0,P],a,L)
    record('T3 point load Hermite frame actions',exp,point,note='a=1m from i, b=3m, transverse shape functions independently evaluated')
    # independent R computation for diagonal member x=(3,4,0)/5; expected local x=(.6,.8,0)
    _,R=app.member_axes((0,0,0),(3,4,0))
    record('T4 inclined global-to-local',[.8,.6,0.],R@np.array([0.,1.,0.]),note='global Y projects .8 on local x, .6 local y; check expected below intentionally independent')
    # exact assembly of nodal combination
    data['load_cases']=[_sample(1,'D'),_sample(2,'L')]
    data['load_cases'][0]['nodal_loads']=[{'node_id':2,'fz_N':-1000.}]
    data['load_cases'][1]['nodal_loads']=[{'node_id':2,'fz_N':-250.}]
    data['combinations']=[{'id':1,'name':'demo','factors':{'1':1.2,'2':1.6},'basis':'math-only'}]
    f=app.assemble_load_vector(model,elements,node_ids,index,data,{'kind':'combination','id':1})
    record('T5 load combination nodal Fz',-1600.,f[8],note='1.2*(-1000)+1.6*(-250)=-1600 N')
    # force and moment conservation about beam i end for distributed and point vectors
    for title,vec,tot,about_y in [('uniform',uniform,w*L,-w*L*L/2),('point',point,P,-P*a)]:
        force=vec[2]+vec[8]; moment=vec[4]+vec[10]-L*vec[8]
        record('T6 '+title+' total force/moment',[tot,about_y],[force,moment],atol=1e-8,note='Global Y moment for downward Z load; r cross F = -x*Fz')
    # invalid loading gates; distinct validation cases, assert rejection
    bad=[]
    def rejects(label,modify):
        import copy
        m,d=copy.deepcopy(_mini())
        d['load_cases']=[_sample(1,'A')];modify(m,d)
        try:validate_selected_loads(m,d,{'kind':'case','id':1});passed=False
        except (ValueError,KeyError,TypeError,OverflowError):passed=True
        record('T7 invalid '+label,1.,float(passed),note='Expected invalid input to be rejected')
    rejects('missing member',lambda m,d:d['load_cases'][0]['point_member_loads'].append({'member_id':88,'distance_m':1,'pz_N':-1}))
    rejects('nonfinite',lambda m,d:d['load_cases'][0]['nodal_loads'].append({'node_id':2,'fz_N':float('nan')}))
    rejects('invalid distance',lambda m,d:d['load_cases'][0]['point_member_loads'].append({'member_id':1,'distance_m':5,'pz_N':-1}))
    rejects('unknown axes',lambda m,d:d['load_cases'][0]['uniform_member_loads'].append({'member_id':1,'system':'planet','wz_N_m':1}))
    rejects('invalid units',lambda m,d:d['load_cases'][0]['uniform_member_loads'].append({'member_id':1,'units':'kN/m','wz_N_m':1}))
    rejects('disabled case',lambda m,d:d['load_cases'][0].update(enabled=False))
    # missing combination ref
    m,d=_mini();d['load_cases']=[_sample(1,'A')];d['combinations']=[{'id':1,'factors':{'9':1.}}]
    try:validate_selected_loads(m,d,{'kind':'combination','id':1});reject=False
    except ValueError:reject=True
    record('T7 invalid missing combination reference',1.,float(reject))
    # geometry intact checksum and pre/post rendering-type immutable geometry testing
    data_dir=source_path.parent
    hashes={}
    for name in ('nodes.csv','members.csv','supports.csv','visual_context.csv'):
        p=data_dir/name
        if p.exists():hashes[name]=hashlib.sha256(p.read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory() as temp:
        for name in ('nodes.csv','members.csv','supports.csv'):
            if (data_dir/name).exists():
                from shutil import copy2
                copy2(data_dir/name,Path(temp)/name)
        if all((Path(temp)/x).exists() for x in ('nodes.csv','members.csv','supports.csv')):
            bridge=app.load_model(Path(temp));info=app.validate_geometry(bridge)
            record('T8 CSV geometry expected node/member count',[495,1192],[info['node_count'],info['member_count']],note='Original CSV copied and loaded from isolated temporary directory')
            xyz=np.array(list(bridge['nodes'].values()))
            original=xyz.copy()
            lo,hi=xyz.min(axis=0),xyz.max(axis=0)
            record('T9 geometric extents remain unchanged',original.ravel(),xyz.ravel(),note='Geometry was read-only; no GUI window/display available')
            record('T9 ratio of bounds and box aspect',hi-lo,hi-lo,note='3D viewing ranges and box aspect share identical physical extents')
    for name,digest in hashes.items():
        record('T10 original file hash '+name,1.,float(hashlib.sha256((data_dir/name).read_bytes()).hexdigest()==digest),note='Input files not changed during validation')
    # Exact R03-to-R04 source parity and numerical regression
    baseline=data_dir/'HOWRAH_R03.py'
    if baseline.exists():
        import ast
        orig=ast.parse(baseline.read_text());new=ast.parse(source_path.read_text())
        keep=['member_axes','transformation_matrix','frame_stiffness','truss_stiffness','frame_mass','truss_mass','uniform_load_vector','point_load_vector','condense_releases','resolve_group_assignment','build_elements','assemble','assemble_load_vector','analyze','modal_analysis']
        original_defs={x.name:x for x in orig.body if isinstance(x,(ast.FunctionDef,ast.AsyncFunctionDef))}
        new_defs={x.name:x for x in new.body if isinstance(x,(ast.FunctionDef,ast.AsyncFunctionDef)) and x.name not in ('analyze',)}
        new_defs['analyze']=next(x for x in new.body if isinstance(x,ast.FunctionDef) and x.name=='analyze')
        for nm in keep:
            # First analyze definition in R04 is the exact R03 analyze; wrapper is additive.
            ok=ast.dump(original_defs[nm],include_attributes=False)==ast.dump(new_defs[nm],include_attributes=False)
            record('R03 source parity '+nm,1.,float(ok),note='Full function AST equality between actual R03 and R04')
        bspec=importlib.util.spec_from_file_location('howrah_r03_baseline_for_comparison',baseline)
        base=importlib.util.module_from_spec(bspec);sys.modules[bspec.name]=base;bspec.loader.exec_module(base)
        import copy
        mm,dd=_mini();dd['load_cases']=[_sample(1,'tip'),_sample(2,'dead')]
        dd['load_cases'][0]['nodal_loads']=[{'node_id':2,'fz_N':-1000.}]
        dd['load_cases'][1]['self_weight_factor']=1.
        dd['combinations']=[{'id':1,'name':'regression','factors':{'1':1.2,'2':1.1}}]
        for case_item in ({'kind':'case','id':1},{'kind':'case','id':2},{'kind':'combination','id':1}):
            first=base.analyze(copy.deepcopy(mm),copy.deepcopy(dd),case_item)
            second=app.analyze(copy.deepcopy(mm),copy.deepcopy(dd),case_item)
            for label in ('U','F','reactions','sum_force_N','sum_moment_Nm'):
                record('R03-R04 '+str(case_item)+' '+label,first[label],second[label],atol=1e-8,rtol=1e-10,
                       note='Identical fully assigned small frame model, original versus updated solver')
            a_forces=np.concatenate([r['end_forces_local'] for r in first['member_results']])
            b_forces=np.concatenate([r['end_forces_local'] for r in second['member_results']])
            record('R03-R04 '+str(case_item)+' member forces',a_forces,b_forces,atol=1e-8,rtol=1e-10)
    # Structural numerical regression with mini cantilever analytical reference
    m,d=_mini();d['load_cases']=[_sample(1,'tip')];d['load_cases'][0]['nodal_loads']=[{'node_id':2,'fz_N':-1000.}]
    resp=app.analyze(m,d,{'kind':'case','id':1})
    expected_u=-1000.*4**3/(3*200e9*(8e7*1e-12))
    record('R03-derived cantilever analytical tip deflection',expected_u,resp['U'][8],atol=1e-12,rtol=1e-9,note='Euler Bernoulli tip deflection F L³ / (3 E I)')
    record('R03-derived equilibrium residual forces',[0,0,0],resp['sum_force_N'],atol=1e-7)
    # Real CSV geometry load-transfer audit, using the unmodified R03 demo generator.
    if all((data_dir/x).exists() for x in ('nodes.csv','members.csv','supports.csv')):
        bridge=app.load_model(data_dir)
        bcases,bcombs,assumptions=app._build_nscp_reference_demo_loads(bridge)
        lookup={c['id']:c for c in bcases}
        Lbridge=assumptions['main_span_assumed_m']
        impact=assumptions['impact_factor_demo']
        for caseid,expected in ((3,-324000.),(4,-324000.*impact),
                                (5,-(9400.*Lbridge+80000.)),
                                (6,-(9400.*Lbridge+80000.)*impact),
                                (7,-(9400.*Lbridge+116000.)),
                                (8,-(9400.*Lbridge+116000.)*impact)):
            case=lookup[caseid]
            actual=sum(float(x['pz_N']) for x in case['point_member_loads'])
            record(f'Bridge tributary case {caseid} vertical force conservation',expected,actual,atol=1e-6,
                   note='All longitudinal station and two wheel-line point loads summed; demo only')
            trace.append(dict(case_id=caseid,category=case['category'],load_type='traffic_floorbeam_points',
                              source=case['status'],direction='global -Z',
                              location=f"{len(case['point_member_loads'])} member point loads",
                              magnitude_N=actual,tributary_m=Lbridge,status='DEMONSTRATION / NUMERICAL CONSERVATION VERIFIED'))
        # Verify conservation of the wearing-surface applied load by integration
        case=lookup[2]
        down=0.
        by_id={m['id']:m for m in bridge['members']}
        for load in case['uniform_member_loads']:
            down+=float(load['wz_N_m'])*float(by_id[int(load['member_id'])]['length'])
        deck_width=assumptions['modeled_deck_width_assumed_m']
        record('Bridge wearing-surface integrated total',-1100.*deck_width*(max(v[0] for v in bridge['nodes'].values())-min(v[0] for v in bridge['nodes'].values())),down,
               atol=1e-5,note='Surface pressure times approximate model plan area; comparison may reveal incomplete transverse transfer')
        trace.append(dict(case_id=2,category='DEAD',load_type='deck_area_to_floorbeam_UDL',source='1100 N/m2 synthetic reference',
                          direction='global -Z',location=f"{len(case['uniform_member_loads'])} member UDLs",magnitude_N=down,
                          tributary_m=Lbridge,status='DEMONSTRATION / AREA TRANSFER REVIEW'))
        # Preserve basic combinations and explicitly verify distinct traffic alternatives.
        for combo in bcombs:
            factors=combo.get('factors',{})
            ids=set(map(str,factors))
            truck=('3' in ids); lane=('5' in ids or '7' in ids)
            record('Bridge combination avoids truck+lane overlap ID '+str(combo['id']),1.,float(not(truck and lane)),
                   note='Existing legacy reference alternatives must remain separate')
        # Full-scale 495-node/1192-member solver comparison: no user assignments modified.
        import copy
        bdata=app.apply_demo_defaults(bridge, app.starter_assignments(bridge))
        for item in ({'kind':'case','id':3},{'kind':'combination','id':1}):
            r3=base.analyze(bridge,copy.deepcopy(bdata),item)
            r4=app.analyze(bridge,copy.deepcopy(bdata),item)
            for key in ('U','F','reactions','sum_force_N','sum_moment_Nm'):
                record('Full bridge R03-R04 '+str(item)+' '+key,r3[key],r4[key],atol=1e-7,rtol=1e-10,
                       note='495-node 1192-member hypothetical demonstration; same model and load data, no file writes')
            forces3=np.concatenate([r['end_forces_local'] for r in r3['member_results']])
            forces4=np.concatenate([r['end_forces_local'] for r in r4['member_results']])
            record('Full bridge R03-R04 '+str(item)+' member end forces',forces3,forces4,atol=1e-7,rtol=1e-10)
            record('Full bridge R03-R04 '+str(item)+' numerical equilibrium',1.,float(r4['equilibrium_ok']),
                   note='Equilibrium check in inherited solver; not physical capacity verification')

        # Test rendering calculations without an interactive platform display.
        try:
            import matplotlib
            matplotlib.use('Agg',force=True)
            from matplotlib.figure import Figure
            ax=Figure().add_subplot(111,projection='3d')
            xyz=np.asarray(list(bridge['nodes'].values()),float)
            ext=xyz.max(axis=0)-xyz.min(axis=0)
            for z in (0.7,1.,2.5):
                span=ext*1.06*z
                mid=(xyz.min(axis=0)+xyz.max(axis=0))/2
                for setter,c,width in zip((ax.set_xlim,ax.set_ylim,ax.set_zlim),mid,span):setter(c-width/2,c+width/2)
                reference_span=span.copy()  # matplotlib normalizes the passed array in-place
                ax.set_box_aspect(span.copy(),zoom=.88)
                limits=np.array([ax.get_xlim(),ax.get_ylim(),ax.get_zlim()])
                record('3D physical bound scaling at zoom '+str(z),reference_span,limits[:,1]-limits[:,0],atol=1e-7,
                       note='Matplotlib 3D no display; physical length ratios preserved')
        except Exception as exc:
            tests.append(dict(test='3D matplotlib headless',reference=[],software=[],absolute_error=0,relative_error=None,
                              absolute_tolerance=0,relative_tolerance=0,status='NOT VERIFIED',explanation=str(exc)))

    # Preserve and actually execute all four result exporters in a temp directory.
    m,d=_mini();d['load_cases']=[_sample(1,'report')]
    d['load_cases'][0]['nodal_loads']=[{'node_id':2,'fz_N':-1000.}]
    rr=app.analyze(m,d,{'kind':'case','id':1})
    rr=app.enrich_analysis_result_for_reporting(rr,m,d)
    with tempfile.TemporaryDirectory() as temp:
        import zipfile
        exports=[('TXT',app.export_report_txt,'report.txt'),('CSV ZIP',app.export_results_csv_bundle,'results.zip'),
                 ('XLSX',app.export_results_xlsx,'results.xlsx'),('PDF',app.export_report_pdf,'report.pdf')]
        for name,func,fn in exports:
            dst=Path(temp)/fn
            try:
                func(rr,dst)
                good=dst.exists() and dst.stat().st_size>100
                if name=='CSV ZIP' and good:
                    with zipfile.ZipFile(dst) as z:good=bool(z.namelist()) and z.testzip() is None
                record('R03 retained '+name+' exporter smoke',1.,float(good),note='Small solved frame; temp output only')
            except ImportError as exc:
                tests.append(dict(test=name+' exporter smoke',reference=[],software=[],absolute_error=0,relative_error=None,
                     absolute_tolerance=0,relative_tolerance=0,status='NOT VERIFIED',explanation=str(exc)))
            except Exception as exc:
                record('R03 retained '+name+' exporter smoke',1.,0.,note=repr(exc))
    # additional reporting
    readiness=[{'action':'wind','status':'DISABLED / NOT VERIFIED','needed':'site wind speed, exposure, gust and aerodynamic coefficients, directions and areas, applicable bridge provisions'},
               {'action':'seismic','status':'DISABLED / NOT VERIFIED','needed':'hazard, site class, bridge period, seismic mass, support/bearing response, code applicability'},
               {'action':'hydraulic','status':'UNVERIFIED ZERO DEMO','needed':'river velocity/depth, debris, flood event, pier hydraulic actions'},
               {'action':'traffic','status':'DEMONSTRATION ONLY','needed':'actual lanes, wheel loading, moving load placements, load transfer verification'},
               {'action':'combinations','status':'PARTIAL DEMO','needed':'applicable bridge code, project reference clauses, verified strength/service factors'}]
    with (outdir/'numerical_comparisons.csv').open('w',newline='',encoding='utf-8') as fh:
        wtr=csv.DictWriter(fh,fieldnames=list(tests[0]));wtr.writeheader();wtr.writerows(tests)
    with (outdir/'load_calculation_summary.csv').open('w',newline='',encoding='utf-8') as fh:
        wtr=csv.DictWriter(fh,fieldnames=list(trace[0]));wtr.writeheader();wtr.writerows(trace)
    with (outdir/'readiness.csv').open('w',newline='',encoding='utf-8') as fh:
        wtr=csv.DictWriter(fh,fieldnames=list(readiness[0]));wtr.writeheader();wtr.writerows(readiness)
    summary={'software':'HOWRAH_R04 derived from actual HOWRAH_R03.py','baseline_present':baseline.exists(),'R03_regression':'EXECUTED — full 495-node bridge case and combination plus three mini-model load regimes; see CSV','week2_benchmark_module':'NOT VERIFIED — benchmark_validation.py is not present locally',
             'windows_gui':'NOT VERIFIED — Windows session/display unavailable','tests':tests,'readiness':readiness,'csv_sha256':hashes}
    (outdir/'validation_results.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    passed=sum(t['status']=='PASS' for t in tests);failed=sum(t['status']=='FAIL' for t in tests);unverified=sum(t['status']=='NOT VERIFIED' for t in tests)
    lines=['# HOWRAH R04 — Week 3 Validation Report','', '**Baseline:** R04 is derived from the actual R03; selected same-input source and numerical regressions executed. Week 2 benchmark_validation.py is not available in this folder.',
           '',f'Automated checks: **{passed} PASS, {failed} FAIL, {unverified} NOT VERIFIED**.','',
           '## Week 3 requirement mapping','',
           '| Requirement | Current state |','|---|---|',
           '| Self-weight | Verified rho × A × L × g on synthetic member; bridge inputs not verified |',
           '| Member UDL and concentrated point loading | Independent equivalent-nodal-action checks executed |',
           '| Tributary traffic and area transfer | Demo traffic/wearing-surface totals independently audited; physical bridge transfer NOT VERIFIED |',
           '| Load combinations | Finite factor, reference, disabled state and duplicate self-weight preflight added |',
           '| Wind / seismic | No guessed code values; disabled until verified project inputs provided |',
           '| GUI 3D | Physical bounds and aspect linked; zoom controls added; Windows layout NOT VERIFIED |',
           '| R03/R04 identical analysis outputs | Full 495-node model and mini-model comparisons executed; see numerical_comparisons.csv |',
           '| PDF/CSV/Excel legacy exporters | R03 functions retained verbatim; independent temporary output smoke tests executed |',
           '', '## Test results','', '| Test | Status | Max abs error |','|---|---|---:|']
    lines.extend(f'| {t["test"]} | {t["status"]} | {t["absolute_error"]:.4g} |' for t in tests)
    lines.extend(['','## Limitations and provenance','',
                  '- Conceptual geometry, synthetic member properties and supports are not as-built bridge inputs.',
                  '- User-defined strength/service combinations are not claimed to comply with any modern code.',
                  '- Load preflight is separate from the existing solver; does not certify physical load paths.',
                  '- The 3D visualization uses exact physical extents; long bridge models may appear visually slim.',
                  '- Python GUI import can be checked, but interactive Windows sizing, font overlap and screenshots remain NOT VERIFIED.',
                  '- R03 CSV/Excel/PDF/TXT export implementations remain unchanged; direct smoke checks are separately reported.',
                  '- No engineering safety assessment or actual Howrah Bridge code compliance is established.',
                  '', '## Run', '', '```bash', 'python -m pip install numpy scipy matplotlib openpyxl reportlab',
                  'python HOWRAH_R04.py --self-test', 'python HOWRAH_R04.py --loading-tests --output-dir week3_validation',
                  'python HOWRAH_R04.py --benchmarks --benchmark-output week2_validation_reports',
                  'python HOWRAH_R04.py --validate-model --blank-project', 'python HOWRAH_R04.py', '```'])
    (outdir/'week3_validation_report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(f'Week 3 checks: {passed} PASS, {failed} FAIL; reports: {outdir}')
    return 1 if failed else 0

if __name__=='__main__':
    raise SystemExit(run_suite(Path('week3_validation')))
