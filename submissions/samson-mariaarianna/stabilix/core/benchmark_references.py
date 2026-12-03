"""Independent Euler–Bernoulli beam equations and planar frame flexibility."""
import numpy as np


def beam_reference(scenario, L, E, I, load):
    EI = E*I
    if scenario in ("Midspan point", "Eccentric point"):
        a = L*(.5 if scenario=="Midspan point" else .35)
        b = L-a
        RA, RB = load*b/L, load*a/L
        peak = L-np.sqrt((L*L-a*a)/3)
        def displacement(x):
            return -(load*b*x*(L*L-b*b-x*x) if x<=a else
                     load*a*(L-x)*(L*L-a*a-(L-x)**2))/(6*L*EI)
        return (RA,RB,0.,max(RA,RB),RA*a,peak,displacement,None,
                "Point load reactions from statics; piecewise Euler–Bernoulli deflection and stationary point.")
    if scenario == "Uniform span":
        return (load*L/2,load*L/2,0.,load*L/2,load*L**2/8,L/2,
                lambda x:-load*x*(L**3-2*L*x*x+x**3)/(24*EI),None,
                "Uniform load; wL/2 reactions, wL²/8 moment and Euler–Bernoulli quartic deflection.")
    if scenario == "Tip force":
        return (load,0.,-load*L,load,load*L,L,lambda x:-load*x*x*(3*L-x)/(6*EI),
                load*L*L/(2*EI),"Cantilever tip force; integrated linear bending moment.")
    if scenario == "Uniform cantilever":
        return (load*L,0.,-load*L*L/2,load*L,load*L*L/2,L,
                lambda x:-load*x*x*(6*L*L-4*L*x+x*x)/(24*EI),load*L**3/(6*EI),
                "Cantilever line load; integrated quadratic bending moment.")
    return (0.,0.,-load,0.,load,L,lambda x:-load*x*x/(2*EI),load*L/EI,
            "Positive global MY at the tip; constant moment and curvature.")


def portal_reference(points, incidence, E, A, I, loads):
    """Build a planar frame from basic axial and end-moment flexibility.

    Work coordinates are X, Z and counterclockwise rotation in the XZ plane
    (the negative of global RY). Integrating the unit axial and end-moment
    fields gives the 3x3 flexibility. Basic deformations are the axial
    extension and rotations relative to each member's chord.
    """
    stiffness = np.zeros((3*len(points),3*len(points)))
    elements = []
    for i,j in incidence:
        delta = np.subtract(points[j],points[i])
        L = np.linalg.norm(delta)
        ex,ez = delta/L
        axial = np.array((-ex,-ez,0,ex,ez,0))
        slope = np.array((ez,-ex,0,-ez,ex,0))/L
        B = np.vstack((axial,np.eye(6)[2]-slope,np.eye(6)[5]-slope))
        flexibility = np.array([[L/(E*A),0,0],[0,2*L/(6*E*I),-L/(6*E*I)],
                               [0,-L/(6*E*I),2*L/(6*E*I)]])
        operator = np.linalg.solve(flexibility,B)
        indices = np.r_[3*i:3*i+3,3*j:3*j+3]
        stiffness[np.ix_(indices,indices)] += B.T@operator
        elements.append((indices,B,operator))
    fixed = np.r_[0:3,9:12]
    free = np.setdiff1d(np.arange(len(stiffness)),fixed)
    U = np.zeros(len(stiffness))
    U[free] = np.linalg.solve(stiffness[np.ix_(free,free)],loads[free])
    return U.reshape(-1,3),(stiffness@U-loads).reshape(-1,3),[B.T@operator@U[idx] for idx,B,operator in elements]
