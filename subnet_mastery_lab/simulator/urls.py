from django.urls import path

from . import views

urlpatterns = [
    path("", views.index, name="simulator"),
    path("labs/", views.lab_list, name="labs"),
    path("labs/<slug:slug>/start/", views.lab_start, name="lab_start"),
    path("<int:pk>/", views.workspace, name="workspace"),
    path("<int:pk>/manage/", views.manage, name="sim_manage"),
    path("<int:pk>/analyse/", views.analyse, name="sim_analyse"),
    path("<int:pk>/save/", views.save, name="sim_save"),
    path("<int:pk>/saveas/", views.saveas, name="sim_saveas"),
    path("<int:pk>/ping/", views.ping, name="sim_ping"),
    path("<int:pk>/reset/", views.reset, name="sim_reset"),
    path("<int:pk>/tick/", views.tick, name="sim_tick"),
    path("troubleshoot/", views.troubleshoot, name="troubleshoot"),
    path("troubleshoot/start/", views.troubleshoot_start, name="troubleshoot_start"),
    path("<int:pk>/stp/", views.stp, name="sim_stp"),
    path("<int:pk>/lab/", views.lab, name="sim_lab"),
]
