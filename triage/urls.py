from django.urls import path

from triage import views

app_name = "triage"

urlpatterns = [
    path("", views.home, name="home"),
    path("check/who/", views.who, name="who"),
    path("check/what/", views.what, name="what"),
    path("check/danger/", views.danger, name="danger"),
    path("check/bite/", views.which_bite, name="which_bite"),
    path("check/where/", views.where, name="where"),
    path("check/photo/", views.photo_step, name="photo"),
    path("check/question/", views.question, name="question"),
    path("check/undo/", views.undo, name="undo"),
    path("check/likely/", views.likely, name="likely"),
    path("check/result/", views.result, name="result"),
    path("check/slip/", views.slip, name="slip"),
    path("emergency/", views.emergency, name="emergency"),
    path("myths/", views.myths, name="myths"),
    path("guess/", views.guess, name="guess"),
    path("prepare/", views.prepare, name="prepare"),
    path("how-patti-knows/", views.how_patti_knows, name="how"),
    path("injuries/", views.injury_list, name="injury_list"),
    path("injuries/<str:injury_id>/", views.injury_page, name="injury_page"),
    path("read/<str:advice_group>/", views.read_aloud, name="read_aloud"),
    path("language/", views.set_language, name="set_language"),
]
