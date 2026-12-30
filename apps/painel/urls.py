from django.urls import path

from apps.painel import views

app_name = "painel"

urlpatterns = [
    path("", views.painel, name="painel"),
    path("krs/", views.kr_lista, name="kr_lista"),
    path("mapa/", views.mapa, name="mapa"),
]
