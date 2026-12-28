"""Seed the six curriculum modules. A slug marks topics that are practisable now."""

from django.db import migrations

CURRICULUM = [
    ("IPv4 Foundations", [("IPv4 addresses and octets", ""), ("Binary numbers and conversion", ""),
                          ("Network and host bits", "cidr")]),
    ("Subnet Masks and CIDR", [("Prefix lengths and borrowed bits", "cidr"), ("CIDR and dotted-decimal masks", "mask")]),
    ("Core Subnet Calculations", [("Network address", "network"), ("Broadcast address", "broadcast"),
                                  ("Total and usable addresses", "hosts")]),
    ("Fast Mental Subnetting", [("Interesting octet and block size", "cidr"), ("Recognising boundaries quickly", "")]),
    ("Practical Subnetting", [("Planning for host requirements", "hosts"), ("Same-network checks", ""),
                              ("Validating host addresses", "")]),
    ("Advanced Subnetting", [("VLSM and address allocation", ""), ("Departmental planning", ""),
                             ("Route summarisation", "")]),
]


def seed(apps, schema_editor):
    Module = apps.get_model("learning", "LearningModule")
    Topic = apps.get_model("learning", "LearningTopic")
    for number, (title, topics) in enumerate(CURRICULUM, start=1):
        module = Module.objects.create(number=number, title=title)
        for order, (topic, slug) in enumerate(topics, start=1):
            Topic.objects.create(module=module, title=topic, practice_slug=slug, order=order)


def unseed(apps, schema_editor):
    apps.get_model("learning", "LearningModule").objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [("learning", "0001_initial")]
    operations = [migrations.RunPython(seed, unseed)]
