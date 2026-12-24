from datetime import datetime, timedelta, timezone

from django.test import TestCase
from mixer.backend.django import mixer

from heroic_api import models
from heroic_api.tasks import delete_ended_planned_statuses_and_capabilities


class TestDeleteEndedPlannedStatusesAndCapabilities(TestCase):
    def setUp(self) -> None:
        super().setUp()
        observatory = mixer.blend(models.Observatory, id='tstObs')
        site = mixer.blend(models.Site, id=f'{observatory.id}.site', observatory=observatory, elevation=3000)
        self.telescope = mixer.blend(models.Telescope, id=f'{site.id}.tel', site=site)
        self.instrument = mixer.blend(models.Instrument, id=f'{self.telescope.id}.inst', telescope=self.telescope)
        now = datetime.now(timezone.utc)
        self.ended = (now - timedelta(days=2), now - timedelta(hours=1))
        self.in_progress = (now - timedelta(hours=1), now + timedelta(hours=1))
        self.future = (now + timedelta(hours=1), now + timedelta(days=2))

    def test_deletes_only_ended_planned_statuses(self):
        for start, end in (self.ended, self.in_progress, self.future):
            mixer.blend(models.PlannedTelescopeStatus, telescope=self.telescope, start=start, end=end)

        delete_ended_planned_statuses_and_capabilities()

        self.assertCountEqual(
            models.PlannedTelescopeStatus.objects.values_list('start', 'end'), [self.in_progress, self.future]
        )

    def test_deletes_only_ended_planned_capabilities(self):
        for start, end in (self.ended, self.in_progress, self.future):
            mixer.blend(models.PlannedInstrumentCapability, instrument=self.instrument, start=start, end=end)

        delete_ended_planned_statuses_and_capabilities()

        self.assertCountEqual(
            models.PlannedInstrumentCapability.objects.values_list('start', 'end'), [self.in_progress, self.future]
        )
