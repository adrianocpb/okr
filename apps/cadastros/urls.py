from django.urls import path

from apps.cadastros import views, views_ciclos

app_name = "cadastros"

urlpatterns = [
    path("empresas/", views.empresa_lista, name="empresa_lista"),
    path("empresas/nova/", views.empresa_nova, name="empresa_nova"),
    path("empresas/<int:pk>/", views.empresa_detalhe, name="empresa_detalhe"),
    path("empresas/<int:pk>/editar/", views.empresa_editar, name="empresa_editar"),
    path("empresas/<int:pk>/arquivar/", views.empresa_arquivar, name="empresa_arquivar"),
    path("empresas/<int:pk>/reativar/", views.empresa_reativar, name="empresa_reativar"),
    path("empresas/<int:empresa_pk>/areas/nova/", views.area_nova, name="area_nova"),
    path("areas/<int:pk>/editar/", views.area_editar, name="area_editar"),
    path("areas/<int:pk>/alternar/", views.area_alternar, name="area_alternar"),
    path("dimensoes/", views.dimensao_lista, name="dimensao_lista"),
    path("dimensoes/nova/", views.dimensao_nova, name="dimensao_nova"),
    path("dimensoes/<int:pk>/editar/", views.dimensao_editar, name="dimensao_editar"),
    path("dimensoes/<int:pk>/alternar/", views.dimensao_alternar, name="dimensao_alternar"),
    path("ciclos/", views_ciclos.ciclo_lista, name="ciclo_lista"),
    path("ciclos/novo/", views_ciclos.ciclo_anual_novo, name="ciclo_anual_novo"),
    path("ciclos/<int:pk>/", views_ciclos.ciclo_detalhe, name="ciclo_detalhe"),
    path("ciclos/<int:pk>/editar/", views_ciclos.ciclo_editar, name="ciclo_editar"),
    path("ciclos/<int:pk>/arquivar/", views_ciclos.ciclo_arquivar, name="ciclo_arquivar"),
    path("ciclos/<int:pk>/reativar/", views_ciclos.ciclo_reativar, name="ciclo_reativar"),
    path(
        "ciclos/<int:pk>/trimestres/novo/",
        views_ciclos.ciclo_trimestre_novo,
        name="ciclo_trimestre_novo",
    ),
    path(
        "ciclos/<int:pk>/trimestres/gerar/",
        views_ciclos.ciclo_gerar_trimestres,
        name="ciclo_gerar_trimestres",
    ),
    path(
        "ciclos/<int:pk>/bimestres/gerar/",
        views_ciclos.ciclo_gerar_bimestres,
        name="ciclo_gerar_bimestres",
    ),
]
