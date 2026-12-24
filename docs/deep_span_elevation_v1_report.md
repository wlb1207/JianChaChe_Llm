# Elevation 1 | Suspended bridge inspection vehicles

**Research only.** `engineering_release: false`. Four accepted ANSYS 18.0 batches. The revised 35.4 m vehicle removed 4,138.11 kg (23.80%) relative to the historical repair. Its peak acceleration per unit force fell from 7.916 to 2.912 mm/s²/N. Both stress and incremental cantilever deflection increased relative to that heavier vehicle.

## Accepted native batches

|Vehicle|kg|Peak MPa|Max stress ratio|Working arm mm / ratio|Working bay mm / ratio|Total arm mm / ratio|Z / Y mm/s²/N|Min rail kN|Headroom mm|Errors / warnings|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|EL1_35_4M_AUTO_REPAIR|13250.277|152.356|0.6593|21.281 / 0.6624|0.796 / 0.0436|38.784 / 0.7545|2.9119 / 0.7614|40.186|2180 / 1800|0 / 0|
|EL2_23_5M_COASTAL_HYBRID|8371.650|89.829|0.4955|16.703 / 0.6210|0.316 / 0.0436|24.106 / 0.5602|5.1009 / 0.4852|14.991|2180 / 1800|0 / 0|
|EL3_34_0M_TRIZONE_CUSTOM|12728.047|109.550|0.5924|20.402 / 0.6274|0.491 / 0.0297|30.617 / 0.5884|5.7115 / 0.4031|34.224|2180 / 1800|0 / 0|
|EL4_45_2M_4RAIL_EQUALIZED|16187.767|125.567|0.5433|13.195 / 0.5832|1.143 / 0.0888|23.465 / 0.6482|3.5874 / 0.3086|14.676|2180 / 1800|0 / 0|

Each STEP was reimported in isolated CadQuery/OCCT. Vehicle vs bridge and internal common volumes were zero. A spanning tree connected all vehicle solids. The clearance check uses the vertical gap over overlapping footprints. All four have 6 mm retaining lip and 14 mm guide clearance. The 445 mm stack required 2245 mm. A 120 mm deep RHS header centered at Y = −320 and two 25 mm side seats per truck remove 65 mm. The center passage between knee plates has 880 mm at the top. Standing height has zero tolerance allowance. Rigid offsets and elastic seats idealize the bogies. Contact connectivity cannot establish weld capacity or wheel kinetics.

## Norm and materials

The [standard listing](https://std.samr.gov.cn/hb/search/stdHBDetailedCNF?id=E3D422193A516ACDE05397BE0A0A1120) identifies JT/T 1430—2022. Numerical gates follow the supplied interpretation and locally verified KnowledgeBase records. For LC2, LC3, LC4 and LC6 subtract LC1 at each node under the same support offset before taking extrema. LC5_live applies rated payload alone, split between the outer platforms. LC5± remains parking wind. The steel arm and bay divisors are 400 and 800. All-aluminum uses 250 and 500. A steel truss zone keeps steel limits. Secondary total limits use 250 and 400. All 16 cross-path comparisons agree, including 15 mm over 5000 mm giving 1.20. These results apply to the elevation entry points. Legacy callers still have their original behavior.

The BOM gives per-part material, mass, cuts, joint callouts and the zone interface schedule. The steel and aluminum data use catalog properties and conservative combination A, undoing pre-applied T6 HAZ derating before applying the welded factor once. Q690D and G10 properties and prices are study assumptions. Fixed isotropic properties and filler requirements require procurement review. BEAM188 end stresses use the worst absolute axial plus biaxial bending corner for each element. Non-beam items enter as distributed attachments via MASS21. G10 is a physical isolator with no beam stiffness credit. Mixed tower interfaces trim 4 mm of chord and shift the tower 8 mm for the adapter. M12 deck sleeves and hardware are explicit. Tower fasteners are specified in the assembly callout. Only the exported steel and hybrid layouts have OCCT evidence. Other material transitions require a new detail and clash check.

The Navier simply supported panel uses 570 × 475 mm, centered 3.5 kN over 200 × 200 mm and 10 mm relative sag. Steel checker is 4 mm. Recessed fasteners use the thicker 16 mm alloy panel. The separate 4/5/6 mm aluminum coupons test the thickness gate. Stair treads, cutouts, bearing, fatigue, buckling, connection strength, ride acceptance and full code compliance require separate review.

## Repair and dynamics

|Native geometry|kg|MPa|Working arm mm|Peak at 2% mm/s²/N|
|---|---:|---:|---:|---:|
|REPAIR_BEFORE|14267.767|295.445|36.862|11.230|
|REPAIR_AFTER|17388.391|125.063|18.117|7.916|
|Autonomous|13250.277|152.356|21.281|2.912|

The historical rows use archived Step 2 binaries with their original portal and fifteen combinations. They lack the new pure-payload set. The separate 64-run, two-level factorial on the compact frame varies root, tie, bearer, ballast, diaphragm and doubler. The first 14-turn preliminary repair exhausted its budget on superseded deck geometry. After geometry correction, ten streamed turns reached 17.061 t in native verification, but longitudinal accelerance was 6.746 against the research gate of 6. A further 168 interaction probes and nine streamed turns, including repeated proposals, led to a 160×80×10 root, 100×80×8 tie, no ballast and sway X bracing throughout. The model selected among observed interactions after native feedback. This is tool-assisted evidence.

Peak accelerance is computed by postprocessing 12 mass-normalized modes, summing complex modal responses at 2% damping. Apply one newton distributed over the landing bearer nodes on each side separately. Measure collocated average acceleration in Z and Y independently. Use 1.5–3 Hz at 0.0025 Hz plus in-band eigenfrequencies. The 6 mm/s²/N limit is an assumed screening threshold. ANSYS supplied prestressed modes, with no direct harmonic transient or field test. Static adjoints use active branches. Bordered eigensystem adjoints include modal shape and normalization changes. Overturning and plate changes are direct. S_i uses full reanalysis of discrete actions, violation reduction divided by 1 + |Δkg| + |ΔRMB|/10. The baseline sway-only probe raised stress utilization from 2.528 to 2.547. Tie stiffness changes also move longitudinal resonances.

## Rail contact

The active set releases negative seat forces and closes penetrated gaps. Alternate both polarities over 15 combined cases. At ±0.5 mm the rigid minimum is 5.911 kN. All four tested elastic settings pass. At ±1 mm only 20 and 40 kN/mm pass. Numerical 6 kN crossings on this model are 4358.295 and 45.433 kN/mm per rail respectively. These high-stiffness extrapolations are model dependent. The 40 kN/mm implementation splits into two coincident UY COMBIN14 springs per rail. Native minima were 19.893 kN nominal and 14.676 kN at ±0.4 mm. No seat released in those cases. A superseded trial had 24 noncoincident-node warnings. The two rejected batches and two superseded zoning studies have separate archive receipts.

## Attribution

|Arm|Feasible|Solved|Mean normalized HV|Spearman ρ|
|---|---:|---:|---:|---:|
|Pure_LLM_Direct|7/144|2/12|0.012414|0.7009|
|Numerical_NoLLM|66/144|10/12|0.047715|0.8859|
|RulePrior_Plus_Numerical|83/144|10/12|0.055030|0.8449|
|LLM_Mechanistic_Coop|86/144|9/12|0.046020|0.9564|

Six bridges, two seeds (31 and 73), twelve fast evaluations per run, including the sensitivity probes. Seeds control numerical variation and are supplied in prompts. They do not make the live endpoint deterministic. Early screening and agent probes group bracing with the root purchasing lot and group ramp joists with the deck alloy. Final hybrid shop models assign the webs by chord cut plane and integrate ramp joists with the steel truss. The two new cases were withheld from the design study. They are synthetic tests. Model-only returned 7/144 feasible. In cooperation the initial numerical probes contributed 19/48, tool-informed model proposals 34/48 and search 33/48. The full arm solved nine runs. The rule-prior arm had higher HV and solved ten. Repeated designs consume budget. No inference of model superiority follows from two seeds.

NSGA-II uses feasibility-first selection, fronts and crowding. Hypervolume integrates feasible boxes to (1,1,0) in (kg/30000, RMB/500000, −reserve). Reserve is one minus the worst utilization including the 6 kN rail shortfall and directional FRF. The RMB proxy sums zone stock, estimated weld labor, section and cutting setup, splice and insulation charges, shop premiums and bogies. The pooled mass-cost rank correlation is 0.8342, compared with the supplied historical 0.9974. Samples differ and these objectives remain correlated.

## Evidence boundary

The JSON contains native per-element checks, case envelopes, WLB receipts, candidate rows, all public SSE exchanges including preliminary attempts, and artifact hashes. The offline command checks the sealed evidence, reconstructs the final input decks and tool exchanges and rereads local ANSYS binaries through the verified WLB links. Keep the main reference checkout, E-drive study and attached WLB available. No credentials are required. A separate repository storage inventory check flags the pre-existing Chapter 5 run_step1_pigp_v4.py outside the editable paths.
