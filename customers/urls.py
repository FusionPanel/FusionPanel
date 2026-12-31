from django.urls import path

from . import api, portal, profiles, routes, views

urlpatterns = [
    path("connections/", routes.connections, name="connections"),
    path("connections/<uuid:pk>/edit/", routes.connections, name="edit-connection"),
    path("connections/<uuid:pk>/change/", routes.toggle, name="toggle-connection"),
    path("client/<uuid:link>/", portal.client, name="client"),
    path("client/<uuid:link>/devices/<uuid:device_id>/", portal.device, name="client-device"),
    path("client/<uuid:link>/code.png", portal.code, name="client-code"),
    path("customers/<uuid:pk>/portal/", portal.manage, name="portal-manage"),
    path("customers/<uuid:pk>/password/", profiles.password, name="vpn-password"),
    path("customers/<uuid:pk>/devices/<uuid:device_id>/openvpn/", profiles.profile, name="profile"),
    path("customers/<uuid:pk>/", views.customer, name="customer"),
    path("customers/<uuid:pk>/update/", views.update, name="customer-update"),
    path("customers/<uuid:pk>/devices/<uuid:device_id>/", views.update, name="device-update"),
]
for kind in ("customers", "plans"):
    urlpatterns += [
        path(f"{kind}/", views.listing, {"kind": kind}, name=kind),
        path(f"{kind}/new/", views.edit, {"kind": kind}, name=kind + "-new"),
        path(f"{kind}/<uuid:pk>/edit/", views.edit, {"kind": kind}, name=kind + "-edit"),
    ]

for kind in ("customers", "plans"):
    urlpatterns += [
        path(f"api/v1/{kind}/", api.collection, {"kind": kind}),
        path(f"api/v1/{kind}/<uuid:pk>/", api.item, {"kind": kind}),
    ]
urlpatterns += [
    path("api/v1/customers/<uuid:pk>/actions/", api.action),
    path("api/v1/customers/<uuid:pk>/devices/", api.add_device),
    path("api/v1/customers/<uuid:pk>/devices/<uuid:device_id>/actions/", api.action),
]
