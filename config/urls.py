
from django.contrib import admin
from django.urls import path, include
from monitor.views import *
from django.contrib.auth import views as auth_views
from django.conf import settings
from django.conf.urls.static import static
from monitor.delayed_traffic import traffic_page, traffic_search, traffic_data, traffic_api, traffic_embed, traffic_embed_data, traffic_api_all

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', dashboard, name='dashboard'),
    path('test-broadcast/', test_broadcast, name='test_broadcast'),
    path("client-info/", client_info, name="client_info"),
    path("raw-logs/", raw_logs, name="raw_logs"),
    path("raw-logs/<str:ac_name>/<str:filename>/", raw_log_viewer, name="raw_log_viewer"),
    path("client-search/", client_search, name="client_search"),
    path("login/", auth_views.LoginView.as_view(template_name="monitor/login.html"), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("client-traffic/", client_traffic, name="client_traffic"),
    path("client-traffic-history/", client_traffic_history, name="client_traffic_history"),
    path('onu/', include('onu_monitor.urls')),
    path("api/location-summary/", location_summary_api, name="location_summary_api"),
    path("profile/", profile_view, name="profile"),
    path("down-up-barangay/", barangay_monitor, name="barangay_monitor"),
    path("traffic/", traffic_page, name="traffic_page"),
    path("traffic/search/", traffic_search, name="traffic_search"),
    path("traffic/data/", traffic_data, name="traffic_data"),
    path("api/traffic/", traffic_api, name="traffic_api"),
    path("embed/<str:token>/", traffic_embed, name="traffic_embed"),
    path("embed/<str:token>/data/", traffic_embed_data, name="traffic_embed_data"),
        path("api/traffic/all/", traffic_api_all, name="traffic_api_all"),
]

if settings.DEBUG:
    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT,
    )