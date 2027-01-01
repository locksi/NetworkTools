"""Saved topologies and lab history. Learned MAC and ARP state is kept separately
(``NetworkTopology.runtime``) from configuration, so a reset never touches it."""

from django.db import models

from learning.models import LearnerProfile


class NetworkTopology(models.Model):
    class Kind(models.TextChoices):
        FREE = "free", "Free practice"
        LAB = "lab", "Lab workspace"

    learner = models.ForeignKey(LearnerProfile, on_delete=models.CASCADE, related_name="topologies")
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=300, blank=True)
    kind = models.CharField(max_length=4, choices=Kind.choices, default=Kind.FREE)
    revision = models.PositiveIntegerField(default=0)
    runtime = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-pk"]


class NetworkDevice(models.Model):
    topology = models.ForeignKey(NetworkTopology, on_delete=models.CASCADE, related_name="devices")
    uid = models.CharField(max_length=16)
    type = models.CharField(max_length=12)
    name = models.CharField(max_length=24)
    x = models.IntegerField(default=0)
    y = models.IntegerField(default=0)
    power = models.BooleanField(default=True)
    gateway = models.CharField(max_length=15, blank=True)
    dns = models.CharField(max_length=15, blank=True)
    # VLANs, spanning tree, IP routing, SVIs, port-channels and router subinterfaces.
    config = models.JSONField(default=dict, blank=True)
    # The saved startup configuration, in the same form as the running one. Null: never saved.
    startup = models.JSONField(null=True, blank=True)

    class Meta:
        ordering = ["pk"]
        constraints = [models.UniqueConstraint(fields=["topology", "uid"], name="unique_device_uid")]


class NetworkInterface(models.Model):
    device = models.ForeignKey(NetworkDevice, on_delete=models.CASCADE, related_name="interfaces")
    name = models.CharField(max_length=10)
    mac = models.CharField(max_length=17)
    enabled = models.BooleanField(default=True)
    ip = models.CharField(max_length=15, blank=True)
    prefix = models.PositiveSmallIntegerField(null=True, blank=True)
    # Switch port settings: mode, access and native VLAN, allowed list, STP cost, routed,
    # channel group, edge port; and a description on any interface.
    config = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["pk"]
        constraints = [models.UniqueConstraint(fields=["device", "name"], name="unique_interface_name")]


class NetworkLink(models.Model):
    topology = models.ForeignKey(NetworkTopology, on_delete=models.CASCADE, related_name="links")
    # One cable per interface at either end; the two sides are also checked together.
    a = models.OneToOneField(NetworkInterface, on_delete=models.CASCADE, related_name="cable_a")
    b = models.OneToOneField(NetworkInterface, on_delete=models.CASCADE, related_name="cable_b")

    class Meta:
        ordering = ["pk"]


class StaticRoute(models.Model):
    device = models.ForeignKey(NetworkDevice, on_delete=models.CASCADE, related_name="routes")
    prefix = models.CharField(max_length=18)
    next_hop = models.CharField(max_length=15)

    class Meta:
        ordering = ["pk"]


class SimulationRun(models.Model):
    """A summary of one ping. Event detail is not stored; old rows are pruned."""

    topology = models.ForeignKey(NetworkTopology, on_delete=models.CASCADE, related_name="runs")
    source = models.CharField(max_length=16)
    destination = models.CharField(max_length=15)
    target = models.CharField(max_length=16, blank=True)  # device owning the destination
    sent = models.PositiveSmallIntegerField()
    received = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-pk"]


class CliSession(models.Model):
    """One open terminal: the mode it is in, its history and its settings. Never configuration."""

    topology = models.ForeignKey(NetworkTopology, on_delete=models.CASCADE, related_name="cli_sessions")
    token = models.CharField(max_length=32, unique=True)
    device = models.CharField(max_length=16)
    state = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["pk"]


class CommandRecord(models.Model):
    """One command line a learner entered and how it went. The evidence for practical competency."""

    learner = models.ForeignKey(LearnerProfile, on_delete=models.CASCADE, related_name="commands")
    topology = models.ForeignKey(NetworkTopology, on_delete=models.SET_NULL, null=True, related_name="commands")
    context = models.CharField(max_length=40, blank=True)   # the lab, challenge or exercise; "" is free practice
    device_type = models.CharField(max_length=12)
    profile = models.CharField(max_length=10)
    mode = models.CharField(max_length=20)
    command = models.CharField(max_length=60, blank=True)   # registry identifier; "" when nothing matched
    outcome = models.CharField(max_length=12)               # see simulator.cli.outcomes
    line = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]
        indexes = [models.Index(fields=["learner", "created_at"], name="command_by_learner")]


class ConfigArchive(models.Model):
    """An earlier configuration of a device, kept so that it can be compared and restored."""

    topology = models.ForeignKey(NetworkTopology, on_delete=models.CASCADE, related_name="archives")
    device = models.CharField(max_length=16)
    reason = models.CharField(max_length=40)
    config = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-pk"]


class NetworkLabAttempt(models.Model):
    class Mode(models.TextChoices):
        GUIDED = "guided", "Guided"
        ASSISTED = "assisted", "Assisted"
        INDEPENDENT = "independent", "Independent"
        TIMED = "timed", "Timed challenge"

    INDEPENDENT_SUCCESS, ASSISTED_SUCCESS = "independent", "assisted"

    learner = models.ForeignKey(LearnerProfile, on_delete=models.CASCADE, related_name="lab_attempts")
    slug = models.CharField(max_length=40)
    seed = models.PositiveIntegerField()
    mode = models.CharField(max_length=12, choices=Mode.choices)
    topology = models.OneToOneField(NetworkTopology, on_delete=models.CASCADE, related_name="lab_attempt")
    hints_used = models.PositiveSmallIntegerField(default=0)
    solution_viewed = models.BooleanField(default=False)
    live_checked = models.BooleanField(default=False)  # watched requirements update while working
    success = models.CharField(max_length=12, blank=True)
    explanation = models.TextField(blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    # Timed challenges only. ``ended_at`` is set when one stops, whether or not it was passed.
    minutes = models.PositiveSmallIntegerField(null=True, blank=True)
    deadline = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    score = models.PositiveSmallIntegerField(null=True, blank=True)     # percent of requirements met

    class Meta:
        ordering = ["-pk"]


class NetworkLabSubmission(models.Model):
    """One verification of one distinct configuration and set of answers."""

    attempt = models.ForeignKey(NetworkLabAttempt, on_delete=models.CASCADE, related_name="submissions")
    fingerprint = models.CharField(max_length=64)
    passed = models.BooleanField()
    results = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]
        constraints = [models.UniqueConstraint(fields=["attempt", "fingerprint"], name="unique_submission")]


class TroubleshootingAttempt(models.Model):
    """One generated fault-finding exercise. The faults are rebuilt from level and seed."""

    learner = models.ForeignKey("learning.LearnerProfile", related_name="troubleshooting",
                                on_delete=models.CASCADE)
    topology = models.OneToOneField(NetworkTopology, related_name="fault_attempt", on_delete=models.CASCADE)
    level = models.CharField(max_length=12)
    seed = models.PositiveIntegerField()
    faults = models.JSONField(default=list)          # fault codes, for reporting
    # Which generator made the exercise. Older ones are always rebuilt with the one they came from.
    generation = models.PositiveSmallIntegerField(default=1)
    cli_only = models.BooleanField(default=False)
    checks = models.PositiveSmallIntegerField(default=0)
    failed_checks = models.PositiveSmallIntegerField(default=0)
    hints_used = models.PositiveSmallIntegerField(default=0)
    gave_up = models.BooleanField(default=False)
    results = models.JSONField(default=list, blank=True)
    last_fingerprint = models.CharField(max_length=64, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    solved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-started_at", "-pk"]

    @property
    def open(self):
        return not (self.solved_at or self.gave_up)

    @property
    def seconds(self):
        return int((self.solved_at - self.started_at).total_seconds()) if self.solved_at else None
