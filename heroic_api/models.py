from django.db import models
from django.db.models import Q
from django.core.validators import MinValueValidator, MaxValueValidator
from django.contrib.gis.db import models as gis_models
from django.contrib.postgres.fields import ArrayField
from django.utils.translation import gettext_lazy as _
from django.contrib.auth.models import User
from rest_framework.authtoken.models import Token


class UserProxy(User):
    # This proxy model exists so the admin interface choices for setting "admin" on the Observatory use email
    # This is because the username is auto generated and makes no sense.
    class Meta:
        proxy = True

    def __str__(self):
        return f'{self.email} - {super().__str__()}'


class Profile(models.Model):
    # This model will store user settings
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    credential_name = models.CharField(max_length=256, blank=True, default='', help_text='Scimma Auth User Scram Credential name')
    credential_password = models.CharField(max_length=256, blank=True, default='', help_text='Scimma Auth User Scram Credential password')
    created = models.DateTimeField(auto_now_add=True, help_text='When this model was created')
    modified = models.DateTimeField(auto_now=True, help_text='When this model was last modified')

    @property
    def api_token(self):
        return Token.objects.get_or_create(user=self.user)[0]

    @property
    def managed_observatories(self):
        return [obs.id for obs in self.user.observatory_set.all()]


class Observatory(models.Model):

    class Meta:
        verbose_name_plural = 'Observatories'

    id = models.CharField(max_length=63, primary_key=True, verbose_name='Observatory ID')
    name = models.CharField(max_length=255, help_text=_('Observatory Name'), verbose_name='Observatory Name')
    admin = models.ForeignKey(UserProxy, null=True, blank=True, on_delete=models.SET_NULL)
    created = models.DateTimeField(auto_now_add=True, help_text='When this model was created')
    modified = models.DateTimeField(auto_now=True, help_text='When this model was last modified')

    def __str__(self):
        return self.name


class Site(models.Model):
    id = models.CharField(max_length=127, primary_key=True, verbose_name='Site ID')
    name = models.CharField(max_length=255, help_text=_('Site Name'), verbose_name='Site Name')
    timezone = models.CharField(default='UTC', max_length=64, help_text=_('Timezone Name'))
    elevation = models.FloatField(
        validators=[MinValueValidator(-500.0), MaxValueValidator(100000.0)],
        help_text=_('Site elevation in meters')
    )
    weather_url = models.URLField(
        max_length=255,
        null=True,
        blank=True,
        help_text=_('Link to page with site weather information')
    )
    observatory = models.ForeignKey(Observatory, on_delete=models.CASCADE, related_name="sites")
    created = models.DateTimeField(auto_now_add=True, help_text='When this model was created')
    modified = models.DateTimeField(auto_now=True, help_text='When this model was last modified')

    def __str__(self):
        return self.name


class Telescope(models.Model):
    id = models.CharField(max_length=191, primary_key=True, verbose_name='Telescope ID')
    name = models.CharField(max_length=255, help_text=_('Telescope Name'), verbose_name='Telescope Name')
    aperture = models.FloatField(
        default=0.0, validators=[MinValueValidator(0)],
        help_text=_('The aperture of this telescope in meters')
    )
    latitude = models.FloatField(
        default=0.0,
        validators=[MinValueValidator(-90.0), MaxValueValidator(90.0)],
        help_text=_('Telescope latitude in decimal degrees')
    )
    longitude = models.FloatField(
        default=0.0,
        validators=[MinValueValidator(-180.0), MaxValueValidator(180.0)],
        help_text=_('Telescope longitude in decimal degrees')
    )
    horizon = models.FloatField(
        default=0.0,
        validators=[MinValueValidator(0), MaxValueValidator(90)],
        help_text=_('Minimum distance from horizion telescope can point without field of view being obscured, in degrees')
    )
    positive_ha_limit = models.FloatField(
        default=0.0,
        validators=[MinValueValidator(0), MaxValueValidator(12)],
        help_text=_('Positive hour-angle limit in hours')
    )
    negative_ha_limit = models.FloatField(
        default=0.0,
        validators=[MinValueValidator(-12), MaxValueValidator(0)],
        help_text=_('Negative hour-angle limit in hours')
    )
    zenith_blind_spot = models.FloatField(
        default=0.0,
        validators=[MinValueValidator(0), MaxValueValidator(180)],
        help_text=_('For AltAz telescopes, radius of zenith blind spot in degrees')
    )
    telescope_url = models.URLField(
        max_length=255,
        null=True,
        blank=True,
        help_text=_('Link to page with telescope information')
    )
    archive_id = models.CharField(
        max_length=255, blank=True, default='', help_text=_("The telescope's code in its observatory's data archive")
    )
    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="telescopes")
    created = models.DateTimeField(auto_now_add=True, help_text='When this model was created')
    modified = models.DateTimeField(auto_now=True, help_text='When this model was last modified')

    def __str__(self):
        return self.name

    @property
    def observatory(self):
        return self.site.observatory


class Instrument(models.Model):

    class SupportedModes(models.TextChoices):
        IMAGER = 'imager', _('Imager')
        SPECTROGRAPH = 'spectrograph', _('Spectrograph')

    id = models.CharField(max_length=255, primary_key=True, verbose_name='Instrument ID')
    name = models.CharField(max_length=255, help_text=_('Instrument name'), verbose_name='Instrument Name')
    available = models.BooleanField(default=True, help_text=_('Whether this Instrument is available or not'))
    instrument_url = models.URLField(
        max_length=255,
        null=True,
        blank=True,
        help_text=_('Link to page with instrument information')
    )
    footprint = gis_models.PolygonField(help_text='Footprint of the CCD of the instrument, in relative coordinates (centered on 0,0)', srid=4326, null=True, blank=True)
    archive_id = models.CharField(
        max_length=255, blank=True, default='',
        help_text=_("The instrument's codes in its observatory's data archive, separated by commas")
    )
    supported_modes = ArrayField(
        models.CharField(max_length=20, choices=SupportedModes.choices), blank=True, default=list,
        help_text=_('Observing modes the instrument supports')
    )
    telescope = models.ForeignKey(Telescope, on_delete=models.CASCADE, related_name="instruments")
    created = models.DateTimeField(auto_now_add=True, help_text='When this model was created')
    modified = models.DateTimeField(auto_now=True, help_text='When this model was last modified')

    def __str__(self):
        return self.name

    @property
    def observatory(self):
        return self.telescope.observatory

class TelescopeStatus(models.Model):

    class Meta:
        verbose_name_plural = 'Telescope Statuses'
        get_latest_by = 'date'
        ordering = ['-date']

    class StatusChoices(models.TextChoices):
        AVAILABLE = 'AVAILABLE', _('Available')
        UNAVAILABLE = 'UNAVAILABLE', _('Unavailable')
        SCHEDULABLE = 'SCHEDULABLE', _('Queue Schedulable')

    date = models.DateTimeField(db_index=True)
    telescope = models.ForeignKey(Telescope, on_delete=models.CASCADE, related_name="statuses")
    status = models.CharField(
        max_length=20, choices=StatusChoices.choices,
        default=StatusChoices.AVAILABLE, help_text=_('Telescope Status')
    )
    reason = models.TextField(blank=True, null=True, help_text=_('Reason for current telescope status'))
    extra = models.JSONField(
        blank=True, default=dict,
        help_text=_('Extra data related to current telescope status')
    )
    created = models.DateTimeField(auto_now_add=True, help_text='When this model was created')

    def __str__(self):
        return f"{self.telescope.name} - {self.status} at {self.date}"

    @property
    def observatory(self):
        return self.telescope.observatory


class TelescopePointing(models.Model):

    class Meta:
        verbose_name_plural = 'Telescope Pointings'
        get_latest_by = 'date'
        ordering = ['-date']
        indexes = [
            # Index when planned = True
            models.Index(
                fields=['planned',],
                name='tp_planned_idx',
                condition=Q(planned=True)
            ),
        ]

    date = models.DateTimeField(db_index=True)
    planned = models.BooleanField(default=False, help_text='This is a planned pointing for the future, it is subject to being deleted once its in the past.')
    telescope = models.ForeignKey(Telescope, on_delete=models.CASCADE, related_name="pointings")
    instrument = models.ForeignKey(
        Instrument, on_delete=models.SET_NULL, blank=True, null=True, related_name="pointings",
        help_text=_('Instrument reference for current pointing')
    )
    target = models.CharField(max_length=255, blank=True, null=True, help_text=_('Target name for current pointing'))
    coordinate = gis_models.PointField(help_text='Central ra/dec for the current pointing in decimal degrees', srid=4326)
    field = gis_models.PolygonField(
        help_text='FOV for the current pointing in decimal degrees', srid=4326, geography=True, spatial_index=True,
        null=True, blank=True
    )
    extra = models.JSONField(
        blank=True, default=dict,
        help_text=_('Extra data related to current pointing')
    )

    def __str__(self):
        return f"{self.telescope.name} - pointing to {self.coordinate.x}, {self.coordinate.y} at {self.date}"

    @property
    def observatory(self):
        return self.telescope.observatory


class InstrumentCapability(models.Model):

    class Meta:
        verbose_name_plural = 'Instrument Capabilities'
        get_latest_by = 'date'
        ordering = ['-date']

    class InstrumentStatus(models.TextChoices):
        AVAILABLE = 'AVAILABLE', _('Available')
        UNAVAILABLE = 'UNAVAILABLE', _('Unavailable')
        SCHEDULABLE = 'SCHEDULABLE', _('Queue Schedulable')

    date = models.DateTimeField(db_index=True)
    instrument = models.ForeignKey(Instrument, on_delete=models.CASCADE, related_name="capabilities")
    status = models.CharField(
        max_length=32, choices=InstrumentStatus.choices,
        default=InstrumentStatus.AVAILABLE,
        help_text=_('Instrument availability status')
    )
    optical_element_groups = models.JSONField(
        blank=True, default=dict, help_text=_('Dictionary of Optical elements available for instrument')
    )
    operation_modes = models.JSONField(
        blank=True, default=dict, help_text=_('Dictionary of Operation modes available for instrument')
    )
    created = models.DateTimeField(auto_now_add=True, help_text='When this model was created')

    def __str__(self):
        return f"{self.instrument.name} - Capability at {self.date}"

    @property
    def observatory(self):
        return self.instrument.observatory


class PlannedTelescopeStatus(models.Model):
    class Meta:
        verbose_name_plural = 'Planned Telescope Statuses'
        get_latest_by = 'date'
        ordering = ['start']

    class StatusChoices(models.TextChoices):
        AVAILABLE = 'AVAILABLE', _('Available')
        UNAVAILABLE = 'UNAVAILABLE', _('Unavailable')
        SCHEDULABLE = 'SCHEDULABLE', _('Queue Schedulable')

    start = models.DateTimeField(db_index=True, help_text='Date when this planned telescope status first applies')
    end = models.DateTimeField(db_index=True, help_text='Date to stop considering this planned telescope status')
    telescope = models.ForeignKey(Telescope, on_delete=models.CASCADE, related_name="planned_statuses")
    status = models.CharField(
        max_length=20, choices=StatusChoices.choices,
        default=StatusChoices.AVAILABLE, help_text=_('Telescope Status')
    )
    reason = models.TextField(blank=True, null=True, help_text=_('Reason for the planned telescope status'))
    extra = models.JSONField(
        blank=True, default=dict,
        help_text=_('Extra data related to the planned telescope status')
    )
    created = models.DateTimeField(auto_now_add=True, help_text='When this model was created')
    modified = models.DateTimeField(auto_now=True, help_text='When this model was last modified')

    def __str__(self):
        return f"{self.telescope.name} - {self.status} from {self.start} to {self.end}"

    @property
    def observatory(self):
        return self.telescope.observatory


class PlannedInstrumentCapability(models.Model):

    class Meta:
        verbose_name_plural = 'Planned Instrument Capabilities'
        get_latest_by = 'date'
        ordering = ['start']

    class InstrumentStatus(models.TextChoices):
        AVAILABLE = 'AVAILABLE', _('Available')
        UNAVAILABLE = 'UNAVAILABLE', _('Unavailable')
        SCHEDULABLE = 'SCHEDULABLE', _('Queue Schedulable')

    start = models.DateTimeField(db_index=True, help_text='Date when this planned instrument capability first applies')
    end = models.DateTimeField(db_index=True, help_text='Date to stop considering this planned instrument capability')
    instrument = models.ForeignKey(Instrument, on_delete=models.CASCADE, related_name="planned_capabilities")
    status = models.CharField(
        max_length=32, choices=InstrumentStatus.choices,
        default=InstrumentStatus.AVAILABLE,
        help_text=_('Instrument availability status')
    )
    optical_element_groups = models.JSONField(
        blank=True, default=dict, help_text=_('Dictionary of Optical elements available for instrument')
    )
    operation_modes = models.JSONField(
        blank=True, default=dict, help_text=_('Dictionary of Operation modes available for instrument')
    )
    created = models.DateTimeField(auto_now_add=True, help_text='When this model was created')
    modified = models.DateTimeField(auto_now=True, help_text='When this model was last modified')

    def __str__(self):
        return f"{self.instrument.name} - Capability from {self.start} to {self.end}"

    @property
    def observatory(self):
        return self.instrument.observatory


class TargetTypes(models.TextChoices):
    ICRS = 'ICRS', _('ICRS')
    MPC_MINOR_PLANET = 'MPC_MINOR_PLANET', _('MPC Minor Planet')
    MPC_COMET = 'MPC_COMET', _('MPC Comet')
    JPL_MAJOR_PLANET = 'JPL_MAJOR_PLANET', _('JPL Major Planet')
