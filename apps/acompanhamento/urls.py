from django.urls import path

from apps.acompanhamento import views

app_name = "acompanhamento"

urlpatterns = [
    path("ciclos/<int:pk>/encerrar/", views.ciclo_encerrar, name="ciclo_encerrar"),
    path("ciclos/<int:pk>/reabrir/", views.ciclo_reabrir, name="ciclo_reabrir"),
    path("krs/atualizar/", views.atualizar_krs, name="atualizar_krs"),
    path("iniciativas/atualizar/", views.atualizar_iniciativas, name="atualizar_iniciativas"),
    path("krs/<int:kr_pk>/checkins/novo/", views.checkin_novo, name="checkin_novo"),
    path("checkins/<int:pk>/retificar/", views.checkin_retificar, name="checkin_retificar"),
    path(
        "iniciativas/<int:iniciativa_pk>/atualizacoes/nova/",
        views.atualizacao_nova,
        name="atualizacao_nova",
    ),
    path(
        "objetivos/<int:objetivo_pk>/linha-do-tempo/",
        views.linha_do_tempo_objetivo,
        name="linha_do_tempo",
    ),
]
