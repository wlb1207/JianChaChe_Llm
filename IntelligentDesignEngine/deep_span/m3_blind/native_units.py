"""Dimensional conversion for coefficient conditioning of a native T1 beam deck.

The numerical base units are centimetres, decanewtons, tonnes and seconds.
The public graph, FE observables and physical thresholds stay in mm, N, t, s.
No change to element types, restraints, load order, solver or log handling.
"""
from collections import Counter
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from . import ac, require, screen
from ..m1_physics import results, native
from ..m1_physics.run_m1_physics_verify import replay
from ..m2_core import high_fidelity as hf

UNITS = dict(length_mm=10, force_n=10, mass_t=1, time_s=1,
             stress_mpa=0.1, moment_nmm=100, spring_n_per_mm=1,
             density_t_per_mm3=0.001, engineering_release=False)


def convert_line(line, counts):
    """Shift decimal exponents exactly. Only the dimensional fields can change."""
    fields = line.split(',')
    code = fields[0]
    targets = ()
    if code == 'N':
        require(len(fields) == 5, 'native node format')
        targets = ((2, -1), (3, -1), (4, -1))
    elif code == 'SECTYPE':
        require(fields[2] == 'BEAM' and fields[3] in ('HREC', 'RECT'),
                'unsupported unit conversion for section')
    elif code == 'SECDATA':
        require(len(fields) in (3, 7), 'unexpected section dimension')
        targets = tuple((i, -1) for i in range(1, len(fields)))
    elif code == 'MP':
        power = {'EX': 1, 'DENS': 3, 'PRXY': 0}[fields[1]]
        targets = ((3, power),) if power else ()
    elif code == 'F':
        require(fields[2] in ('FX', 'FY', 'FZ', 'MX', 'MY', 'MZ'), 'unknown load type')
        targets = ((3, -1 if fields[2].startswith('F') else -2),)
    elif code == 'D':
        require(fields[2] in ('UX', 'UY', 'UZ'), 'unknown imposed displacement')
        targets = ((3, -1),)
    elif code == 'R':
        # The point mass (tonnes) and spring stiffness (daN/cm = N/mm) are invariant.
        require(len(fields) == 3, 'unexpected real constants')
    else:
        require(code in UNCHANGED, 'unreviewed command in conversion '+code)
    for i, exponent in targets:
        before = Decimal(fields[i])
        after = before.scaleb(exponent)
        fields[i] = str(after)
        require(before.is_finite() and Decimal(fields[i]).scaleb(-exponent) == before,
                'loss of precision in conversion')
    counts[code] += 1
    return ','.join(fields)


UNCHANGED = frozenset(('/BATCH', '/TITLE', '/PREP7', '/NOPR', '/GOPR', '/COPY', '/POST1',
                       '/SOLU', '/EXIT', 'ET', 'KEYOPT', 'TYPE', 'MAT', 'SECNUM', 'EN', 'E',
                       'REAL', 'CERIG', 'ALLSEL', 'FINISH', 'ANTYPE', 'NLGEOM', 'PSTRES',
                       'EMATWRITE', 'LUMPM', 'EQSLV', 'NSUBST', 'KBC', 'OUTRES', 'FDELE',
                       'DDELE', 'TIME', 'SOLVE', 'FILE', 'SET', '*GET', '*CFOPEN', '*VWRITE',
                       '(E25.16)', '*CFCLOS', 'MODOPT', 'MXPAND', 'BUCOPT'))


def convert(raw):
    counts = Counter()
    lines = raw.decode('ascii').splitlines()
    require(len(lines[2]) == 66 and lines[2].startswith('! '), 'missing graph seal')
    converted = [line if i == 2 else convert_line(line, counts)
                 for i, line in enumerate(lines)]
    require(counts['TIME'] and counts['SOLVE'] and counts['N'] and counts['R'] and counts['F'],
            'incomplete beam model')
    converted.insert(3, '! Unit system cm daN tonne second. engineering_release false')
    return ('\n'.join(converted)+'\n').encode('ascii'), dict(counts)


def deck(g, spec):
    return convert(hf.deck(g, spec))[0]


class ResultsInMillimetres:
    """Expose just the RST fields used by the immutable T1 extractor in its original units."""

    def __init__(self, filename):
        self.stem = Path(filename).stem
        self.source = results.reader.read_binary(filename)
        self.time_values = self.source.time_values
        self.nsets = self.source.nsets
        if self.stem == 'static0':
            mesh = self.source.mesh
            self.mesh = SimpleNamespace(nodes=mesh.nodes*UNITS['length_mm'],
                                        material_type=mesh.material_type, enum=mesh.enum,
                                        ekey=mesh.ekey)

    def nodal_solution(self, index):
        ids, vector = self.source.nodal_solution(index)
        u = np.array(vector, dtype=float, copy=True)
        require(u.shape[1] == 6, 'unexpected native DOF')
        if self.stem in ('modal', 'modalpre'):
            # With unchanged mass and time units the translational components of
            # mass-normalized modes are invariant. Rotations have inverse length.
            u[:, 3:] /= UNITS['length_mm']
        else:
            # A buckling shape has an arbitrary common scalar. Preserve the
            # translation to rotation length ratio for compression-work shares.
            u[:, :3] *= UNITS['length_mm']
        return ids, u

    def nodal_reaction_forces(self, index):
        reaction, ids, dofs = self.source.nodal_reaction_forces(index)
        require(self.stem == 'static0' and np.isin(dofs, [1, 2, 3]).all(),
                'unexpected moment support')
        return reaction*UNITS['force_n'], ids, dofs

    def element_solution_data(self, index, kind):
        require(self.stem == 'static0' and kind == 'EMS', 'unexpected result channel')
        ids, values, extra = self.source.element_solution_data(index, kind)
        # Only the BEAM188 axial forces and corner stress terms are consumed.
        # Keep all other channels in the native binary accessible through source.
        rows = []
        for original in values:
            if original is None or len(original) < 40:
                rows.append(original)
                continue
            row = np.array(original[:40], dtype=float, copy=True)
            row[0] *= UNITS['force_n']
            row[30:40] *= UNITS['stress_mpa']
            rows.append(row)
        return ids, rows, extra


reader = SimpleNamespace(read_binary=ResultsInMillimetres)
modal_results = screen.bind(results.modal_results, reader=reader)
_extract = screen.bind(results.extract, reader=reader, modal_results=modal_results)


def extract(spec, g, folder, fast):
    """T1 check_log, balance, geometry, mass, modal and load-history tests remain mandatory."""
    ac.fem.check_log(folder)
    require(deck(g, spec) == (folder/'frame.inp').read_bytes(), 'conditioned deck drift')
    data, modes, field = _extract(spec, g, folder, fast)
    data['native_binary_units'] = UNITS
    data['reported_units'] = 'mm N MPa tonne s Hz'
    data['input_mm_sha256'] = ac.hashlib.sha256(hf.deck(g, spec)).hexdigest()
    return data, modes, field


def replay_in_mm(spec, g, folder, fast):
    fn = screen.bind(replay, reader=reader, modal_results=modal_results, extract=extract)
    return fn(spec, g, folder, fast)


def normalized_attempt(prepare, geometry, run, checked_extract):
    """Inject the input/output unit adapter locally, without modifying the T1 modules."""
    api = SimpleNamespace(reader=reader, extract=checked_extract, md=results.md)
    return screen.bind(hf.attempt, RUN=run, prepare=prepare, geometry=geometry,
                       results=api, replay=replay_in_mm)

