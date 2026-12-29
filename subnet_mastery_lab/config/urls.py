from django.urls import include, path

urlpatterns = [
    path("simulator/", include("simulator.urls")),
    path("", include("learning.urls")),
]
