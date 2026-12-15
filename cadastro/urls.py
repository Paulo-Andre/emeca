from django.urls import path
from . import views
from .cep import consultar_cep

urlpatterns = [
    path("matricula-online/cep/", consultar_cep, name="matricula_cep"),
    path("matricula/", views.cadastrar, name="matricula"),
    path("matricula-online/", views.matricula_publica, name="matricula_publica"),
]
