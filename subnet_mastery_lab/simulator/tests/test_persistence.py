"""Saving switching configuration, legacy topologies and the 0002 migration."""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from learning.models import LearnerProfile
from simulator.models import NetworkTopology
from simulator.services import configuration, simulation, store, topology

from .builders import build, find, host, interface, multilayer, ping, stick, switch, triangle, two_vlans
from learning.tests.schema import restore_latest
from learning.tests.base import SignedInTestCase as TestCase  # noqa: F811


class SwitchingPersistence(TestCase):
    def round_trip(self, document):
        row = store.create(LearnerProfile.local(), "n", document)
        return store.load(NetworkTopology.objects.get(pk=row.pk))

    def test_vlans_ports_and_trunks_survive(self):
        doc = two_vlans(native=10, allowed="10,20")
        find(doc, "s1")["vlans"][1].update(name="Sales", color="#112233", active=False)
        interface(doc, "s1", "Port7")["cost"] = 4
        doc = topology.normalise(doc)
        self.assertEqual(self.round_trip(doc), doc)

    def test_subinterfaces_svis_and_stp_survive(self):
        for doc in (stick(native_vlan=10), multilayer(routes=[("0.0.0.0/0", "192.168.10.10")]),
                    triangle((4096, 8192, 12288))):
            self.assertEqual(self.round_trip(doc), doc)

    def test_reloaded_network_behaves_the_same(self):
        for doc, source, target in ((stick(), "p10", "192.168.20.10"), (multilayer(), "p10", "192.168.20.10")):
            loaded = self.round_trip(doc)
            self.assertTrue(ping(loaded, source, target)[0]["success"])

    def test_a_topology_saved_without_new_fields_loads_with_defaults(self):
        doc = build([switch("s1"), host("a", "10.0.0.1/24"), host("b", "10.0.0.2/24")], ("a", "s1"), ("b", "s1"))
        row = store.create(LearnerProfile.local(), "old", doc)
        row.devices.update(config={})           # exactly what Milestone 5 rows look like after migrating
        for device in row.devices.all():
            device.interfaces.update(config={})
        loaded = store.load(row)
        self.assertEqual(interface(loaded, "s1", "Port1")["mode"], "access")
        self.assertFalse(find(loaded, "s1")["stp"]["enabled"])
        self.assertTrue(ping(loaded, "a", "10.0.0.2")[0]["success"])
        self.assertFalse(simulation.analyse(loaded)["uses_vlans"])


class SwitchingMigration(TransactionTestCase):
    serialized_rollback = True

    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate([("simulator", target)])
        executor.loader.build_graph()
        return executor.loader.project_state([("simulator", target)]).apps

    def test_milestone_5_networks_survive_the_upgrade(self):
        self.addCleanup(restore_latest)
        apps = self.migrate("0001_initial")
        learner = LearnerProfile.local()
        row = apps.get_model("simulator", "NetworkTopology").objects.create(learner_id=learner.pk, name="M5")
        device = apps.get_model("simulator", "NetworkDevice").objects.create(
            topology=row, uid="s1", type="switch", name="SW1")
        apps.get_model("simulator", "NetworkInterface").objects.create(
            device=device, name="Port1", mac="02:00:00:00:00:01", enabled=False)
        restore_latest()
        loaded = store.load(NetworkTopology.objects.get(name="M5"))
        port = interface(loaded, "s1", "Port1")
        self.assertEqual((port["enabled"], port["mode"], port["vlan"]), (False, "access", 1))

    def test_what_a_device_had_before_startup_configurations_becomes_its_startup_configuration(self):
        self.addCleanup(restore_latest)
        apps = self.migrate("0004_networklabattempt_live_checked")
        row = apps.get_model("simulator", "NetworkTopology").objects.create(
            learner_id=LearnerProfile.local().pk, name="M6")
        devices, ports = (apps.get_model("simulator", n) for n in ("NetworkDevice", "NetworkInterface"))
        switch_row = devices.objects.create(topology=row, uid="s1", type="switch", name="SW1",
                                            config={"vlans": [{"id": 10, "name": "Sales"}]})
        ports.objects.create(device=switch_row, name="Port1", mac="02:00:00:00:00:01",
                             config={"mode": "access", "vlan": 10})
        router_row = devices.objects.create(topology=row, uid="r1", type="router", name="R1")
        apps.get_model("simulator", "StaticRoute").objects.create(
            device=router_row, prefix="10.9.0.0/24", next_hop="10.1.0.2")
        devices.objects.create(topology=row, uid="p1", type="pc", name="PC1", gateway="10.0.0.1")
        restore_latest()
        loaded = store.load(NetworkTopology.objects.get(name="M6"))
        for uid in ("s1", "r1"):
            device = find(loaded, uid)
            self.assertEqual(configuration.status(device), configuration.SAVED)
            self.assertEqual(configuration.reloaded(loaded, device), device)
        self.assertEqual(find(loaded, "r1")["startup"]["routes"], [{"prefix": "10.9.0.0/24", "next_hop": "10.1.0.2"}])
        self.assertNotIn("startup", find(loaded, "p1"))
