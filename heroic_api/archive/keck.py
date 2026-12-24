"""Searches of the Keck Observatory Archive (KOA)"""
import csv
import io
import math
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timezone as dt_timezone
from urllib.parse import urlencode

import requests
from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.translation import gettext_lazy as _

from heroic_api.archive.archive import (SPECTRUM_BOX_HALF_WIDTH, Archive, ArchiveModes, ArchiveQuery, ArchiveSearch,
                                        MatchTypes, ReductionLevels, SearchResult, archive_codes, as_float)

# Paths on settings.KOA_BASE_URL
KOA_TAP_PATH = 'TAP/sync'
KOA_RAW_FILE_PATH = 'cgi-bin/getKOA/nph-getKOA'
KOA_PROCESSED_FILE_PATH = 'cgi-bin/KoaAPI/nph-dnloadL1data'

# KOA has a table of raw frames for each instrument, koa_<code>. These are the conditions on each instrument's table
# that select its frames in each observing mode, or empty to select all of them.
KECK_MODE_TERMS = {
    ArchiveModes.IMAGING: {
        'deimos': "obsmode = 'imaging'",
        'esi': "obsmode = 'image'",
        'lris': "obsmode = 'IMAGING'",
        # MOSFIRE's modes are prefixed by the filter
        'mosfire': "obsmode like '%-imaging'",
        # Each NIRC2 frame also has an identical copy, whose koaid ends in _unp
        'nirc2': "koaid not like '%unp.fits'",
        'osiris': "instr = 'imag'",
    },
    ArchiveModes.SPECTROSCOPY: {
        'deimos': "obsmode in ('longslit', 'mos')",
        'esi': "obsmode in ('high', 'low')",
        'hires': '',
        # Leaves out the focal plane camera
        'kcwi': "camera in ('BLUE', 'RED')",
        'kpf': '',
        'lris': "obsmode = 'SPEC'",
        'mosfire': "obsmode like '%-spectroscopy'",
        # NIRES and NIRSPEC have slit-viewing cameras, which are left out
        'nires': "instr = 'spec'",
        'nirspec': "camera = 'SPEC'",
        'osiris': "instr = 'spec'",
    },
}

# The column or expression giving the filter name in each instrument's table. Instruments not listed don't record one.
KECK_FILTER_COLUMNS = {
    'deimos': 'filter',
    'esi': 'filter',
    'hires': 'fil1name',
    # Only KCWI's blue camera records a filter. Its koaids start with KB.
    'kcwi': "case when koaid like 'KB.%' then bfiltnam end",
    # LRIS records both of its cameras' filters in every frame. The blue camera's koaids start with LB.
    'lris': "case when koaid like 'LB.%' then blufilt else redfilt end",
    'mosfire': 'filter',
    'nirc2': 'filter',
    'nires': 'filter',
    'nirspec': 'filter',
    'osiris': 'filter',
}

# The instruments that KOA has processed products of in each observing mode
KECK_PROCESSED_CODES = {
    ArchiveModes.IMAGING: ('nirc2',),
    ArchiveModes.SPECTROSCOPY: ('deimos', 'esi', 'kcwi', 'kpf', 'nires'),
}
# The most raw frames a query keeps, whatever the row limit. Their products are looked up with a list of their koaids,
# and KOA's database takes at most this many values in a list.
KECK_ROW_CAP = 1000
# Each raw frame has a few products, and is also listed with every calibration product made from its night's data
KECK_PRODUCT_ROW_CAP = 100 * KECK_ROW_CAP

KECK_RAW_COLUMNS = [
    'koaid', 'filehand', 'utdatetime', 'ra', 'dec', 'targname', 'object', 'telescop', 'koaimtyp', 'elaptime',
    'semid', 'propint'
]


class KeckArchive(Archive):
    """The Keck Observatory Archive (KOA).

    KOA has a table of raw frames for each instrument, so a search queries each instrument's table, all in parallel.
    KOA only records each frame's pointing, so every match is approximate. Imaging queries select pointings within
    the radius of the circle that holds the instrument's footprint at any rotation, so instruments without a footprint
    aren't searched in imaging. Spectrum queries select pointings within 40" of the position.

    KOA keeps processed products in a separate table without positions, filed under the raw frame each came from.
    A query for processed frames finds the instrument's raw frames, then looks up their products. KOA can only look up
    the products of KECK_ROW_CAP raw frames at once, so every query keeps at most that many raw frames, whatever the
    row limit, and is truncated if it found more. Instruments without processed products in KOA aren't queried for them.
    """
    id = 'keck'
    name = _('Keck Observatory Archive')

    def match(self, mode: str) -> str:
        return MatchTypes.APPROXIMATE

    def instrument_keys(self, instrument, mode: str) -> list:
        if mode == ArchiveModes.IMAGING and not instrument.footprint:
            return []
        return [code.lower() for code in archive_codes(instrument) if code.lower() in KECK_MODE_TERMS[mode]]

    def frame_key(self, frame: dict):
        return frame['instrument']

    def fetch(self, query: ArchiveQuery, search: ArchiveSearch) -> SearchResult:
        # The radius around the position that each instrument's frames are matched within. An imager's holds its
        # footprint, whose coordinates are offsets in degrees from its center, at any rotation.
        radii = {
            code: (max(math.hypot(x, y) for x, y in instrument.footprint.exterior_ring.coords)
                   if search.mode == ArchiveModes.IMAGING else SPECTRUM_BOX_HALF_WIDTH)
            for instrument in search.instruments for code in self.instrument_keys(instrument, search.mode)
        }
        codes = sorted(radii)
        if query.reduction_level == ReductionLevels.PROCESSED:
            codes = [code for code in codes if code in KECK_PROCESSED_CODES[search.mode]]
        if not codes:
            # Processed data was asked for from instruments that only have raw data
            return SearchResult(frames=[], truncated=False)
        # Use a threadpool for concurrent queries since Keck requires a separate query per instrument
        with ThreadPoolExecutor(max_workers=len(codes)) as executor:
            results = list(executor.map(
                lambda code: self._instrument_frames(query, search.mode, code, radii[code]), codes
            ))
        return SearchResult([frame for frames, _truncated in results for frame in frames],
                            any(truncated for _frames, truncated in results))

    @staticmethod
    def _instrument_frames(query: ArchiveQuery, mode: str, code: str, radius: float) -> tuple:
        """Query one instrument's table, and look up the products of the raw frames found if processed frames are
        searched for

        Parameters:
            radius: Degrees around the position that a search by position matches frames' pointings within
        Returns:
            tuple of the frames found and whether either query had more than the row limit
        """
        date_format = 'yyyy-mm-dd HH24:MI:SS'
        terms = [
            f"utdatetime between to_date('{query.start:%Y-%m-%d %H:%M:%S}', '{date_format}') "
            f"and to_date('{query.end:%Y-%m-%d %H:%M:%S}', '{date_format}')",
            # Leaves out calibrations and acquisitions
            "koaimtyp = 'object'",
        ]
        if KECK_MODE_TERMS[mode][code]:
            terms.append(KECK_MODE_TERMS[mode][code])
        if query.target_name:
            # Matches either name a frame records, ignoring case: the target from the telescope's star list, or the
            # OBJECT header the observer set
            name = query.target_name.lower().replace("'", "''")
            terms.append(f"(lower(targname) = '{name}' or lower(object) = '{name}')")
        else:
            terms.append(f"contains(point('icrs', ra, dec), "
                         f"circle('icrs', {query.ra:.6f}, {query.dec:.6f}, {radius:.6f})) = 1")
        columns = KECK_RAW_COLUMNS
        if code in KECK_FILTER_COLUMNS:
            columns = columns + [f'{KECK_FILTER_COLUMNS[code]} as filter_name']
        row_limit = min(query.row_limit, KECK_ROW_CAP)
        # Asking for one more frame than the limit shows whether the archive holds more
        rows = _koa_rows(f"select {', '.join(columns)} from koa_{code} where {' and '.join(terms)} "
                         'order by utdatetime desc', row_limit + 1)
        truncated = len(rows) > row_limit

        now = timezone.now()
        frames = []
        for row in rows[:row_limit]:
            # KOA gives UTC times without a time zone
            observation_date = parse_datetime(row['utdatetime']).replace(tzinfo=dt_timezone.utc)
            # A frame becomes public its proprietary period, in months, after it was taken
            public_date = observation_date + relativedelta(months=int(row['propint'] or 0))
            # We should only be getting back public frames, but this check ensures it
            if public_date > now:
                continue
            frames.append({
                'id': row['koaid'],
                'filename': row['koaid'],
                'url': f"{settings.KOA_BASE_URL}{KOA_RAW_FILE_PATH}?"
                       f"{urlencode({'filehand': row['filehand']}, safe='/')}",
                'observation_date': observation_date,
                'ra': as_float(row['ra']),
                'dec': as_float(row['dec']),
                # 'object' is most often the target name, but fall back on 'targname', which is often telescope state
                'target_name': row['object'] or row['targname'],
                'telescope': row['telescop'],
                'instrument': code,
                'filter': row.get('filter_name'),
                'exposure_time': as_float(row['elaptime']),
                'observation_type': row['koaimtyp'],
                'reduction_level': 'lev0',
                'processed': False,
                'proposal_id': row['semid'],
                'public_date': public_date,
            })
        if query.reduction_level == ReductionLevels.RAW or code not in KECK_PROCESSED_CODES[mode] or not frames:
            return frames, truncated

        sources = {frame['id']: frame for frame in frames}
        koaids = ', '.join(f"'{koaid}'" for koaid in sources)
        products = _koa_rows('select koaid, instrument, ingesttype, filehand from koa_reduced_data '
                             f"where koaid in ({koaids}) and filetype = 'FITS'", KECK_PRODUCT_ROW_CAP)
        # KOA stops at the cap without saying so, so a lookup that reaches it may be missing products
        truncated = truncated or len(products) >= KECK_PRODUCT_ROW_CAP
        processed = []
        for product in products:
            source = sources[product['koaid']]
            filename = os.path.basename(product['filehand'])
            # Ignore calibration frames, which do not have the products koaid in their filename
            if source['id'].removesuffix('.fits') not in filename:
                continue
            download = {'instrument': product['instrument'], 'koaid': product['koaid'], 'filehand': product['filehand']}
            processed.append({
                **source,
                # Products of different reduction levels can share a filename
                'id': product['filehand'],
                'filename': filename,
                'url': f'{settings.KOA_BASE_URL}{KOA_PROCESSED_FILE_PATH}?{urlencode(download, safe="/")}',
                'reduction_level': product['ingesttype'],
                'processed': True,
            })
        processed.sort(key=lambda frame: frame['observation_date'], reverse=True)
        truncated = truncated or len(processed) > query.row_limit
        processed = processed[:query.row_limit]
        if query.reduction_level == ReductionLevels.PROCESSED:
            return processed, truncated
        return frames + processed, truncated


def _koa_rows(adql: str, row_limit: int) -> list:
    """Run an ADQL query on KOA's TAP service, giving each row as a dict with None for empty values"""
    response = requests.post(
        f'{settings.KOA_BASE_URL}{KOA_TAP_PATH}',
        data={'request': 'doQuery', 'lang': 'ADQL', 'format': 'csv', 'maxrec': row_limit, 'query': adql},
        timeout=settings.ARCHIVE_QUERY_TIMEOUT
    )
    response.raise_for_status()
    reader = csv.DictReader(io.StringIO(response.text))
    # KOA sometimes answers a query that failed with a successful response holding the error message. Every query
    # here selects koaid, so a table without it is an error.
    if 'koaid' not in (reader.fieldnames or []):
        raise RuntimeError(f'KOA query failed: {response.text.strip()[:300]}')
    return [{key: value or None for key, value in row.items()} for row in reader]
