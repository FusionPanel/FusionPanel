from datetime import timedelta

from django.test import TestCase

from accounts.models import PanelUser

from .models import GIB, Audit, Customer, Device, Plan
from .services import first_connection


class CustomerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.operator = PanelUser.objects.create_superuser("owner")
        cls.customer = Customer.objects.create(username="alice", openvpn=True, duration=7, quota_gib=2)
        cls.device = Device.objects.create(customer=cls.customer, name="Phone")

    def setUp(self):
        self.client.force_login(self.operator)
        self.path = f"/customers/{self.customer.pk}/"

    def test_pages(self):
        for path in [
            "/customers/",
            "/customers/new/",
            self.path,
            self.path + "edit/",
            "/plans/",
            "/plans/new/",
        ]:
            self.assertEqual(self.client.get(path).status_code, 200)
        self.assertContains(self.client.get("/customers/?q=ali"), "alice")
        self.assertNotContains(self.client.get("/customers/?q=bob"), "alice")
        self.client.cookies["django_language"] = "fa"
        self.assertContains(self.client.get(self.path), "دستگاه‌ها")

    def test_assignment(self):
        self.assertRedirects(
            self.client.post(
                "/plans/new/", {"name": "Basic", "duration": 30, "openvpn": "on", "quota_gib": 2}
            ),
            "/plans/",
        )
        plan = Plan.objects.get()
        response = self.client.post(
            "/customers/new/", {"username": "Bob", "apply_plan": plan.pk, "enabled": "on"}
        )
        item = Customer.objects.get(username="bob")
        self.assertRedirects(response, f"/customers/{item.pk}/")
        self.assertEqual(item.duration, 30)
        plan.duration = 10
        plan.save()
        item.refresh_from_db()
        self.assertEqual(item.duration, 30)
        self.assertTrue(item.openvpn)
        self.assertEqual(Audit.objects.count(), 2)

    def test_update(self):
        post = self.path + "update/"
        self.client.post(post, {"action": "disable"})
        self.assertFalse(first_connection(self.device.pk, "openvpn"))
        self.client.post(post, {"action": "enable"})
        self.client.post(post, {"action": "extend", "days": 3})
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.duration, 10)
        self.assertFalse(first_connection(self.device.pk, "amneziawg"))
        self.assertTrue(first_connection(self.device.pk, "openvpn"))
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.state_at(self.customer.deadline), "expired")
        self.assertEqual(self.customer.deadline, self.customer.first_use + timedelta(days=10))
        Customer.objects.update(uploaded=GIB, downloaded=GIB)
        self.assertFalse(first_connection(self.device.pk, "openvpn"))
        period = self.customer.usage_period
        self.client.post(post, {"action": "reset"})
        self.customer.refresh_from_db()
        self.assertNotEqual(self.customer.usage_period, period)
        started = self.customer.first_use
        self.assertTrue(first_connection(self.device.pk, "openvpn"))
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.first_use, started)
        self.assertEqual(self.customer.uploaded + self.customer.downloaded, 0)

    def test_devices(self):
        self.client.post(self.path + "update/", {"action": "add", "name": "Phone"})
        self.assertEqual(Device.objects.count(), 1)
        self.client.post(self.path + "update/", {"action": "add", "name": "Tablet"})
        self.assertEqual(Device.objects.count(), 2)
        other = Customer.objects.create(username="eve", trusttunnel=True)
        self.assertEqual(
            self.client.post(
                f"/customers/{other.pk}/devices/{self.device.pk}/", {"action": "disable"}
            ).status_code,
            404,
        )
        self.client.post(self.path + f"devices/{self.device.pk}/", {"action": "disable"})
        self.assertFalse(first_connection(self.device.pk, "openvpn"))

    def test_reject_invalid(self):
        for extra in [
            {},
            {"duration": 0, "openvpn": True},
            {"openvpn": True, "duration": 1, "expires_at": "2030-01-02T03:04"},
        ]:
            self.client.post("/customers/new/", dict(username="bad", **extra))
        self.assertEqual(Customer.objects.count(), 1)
        self.assertEqual(self.client.get(self.path + "update/").status_code, 405)
        self.client.force_login(PanelUser.objects.create_user("other"))
        self.assertEqual(self.client.post(self.path + "update/", {"action": "disable"}).status_code, 302)
        self.assertEqual(Audit.objects.count(), 0)

    def test_counter_replay_and_reset(self):
        import uuid

        from .models import Usage
        from .services import account

        self.assertTrue(first_connection(self.device.pk, "openvpn"))
        first, second = uuid.uuid4(), uuid.uuid4()
        args = (self.device.pk, "openvpn", first)
        account(*args, 100, 200)
        account(*args, 100, 200)
        with self.assertRaises(ValueError):
            account(*args, 90, 210)
        self.assertEqual(Usage.objects.count(), 1)
        self.client.post(self.path + "update/", {"action": "reset"})
        account(*args, 150, 210)
        account(self.device.pk, "openvpn", second, 20, 10)
        self.customer.refresh_from_db()
        self.assertEqual((self.customer.uploaded, self.customer.downloaded), (70, 20))
        self.assertEqual(Usage.objects.count(), 3)
        self.assertEqual(account(*args, GIB, GIB), "enabled")
        self.assertEqual(account(*args, GIB + 300, GIB), "exhausted")

    def test_api(self):
        endpoint = "/api/v1/customers/"
        data = {"username": "bob", "notes": "private", "amneziawg": True}
        kwargs = {"content_type": "application/json"}
        created = self.client.post(endpoint, data, **kwargs)
        self.assertEqual(created.status_code, 201, created.content)
        url = endpoint + created.json()["id"] + "/"
        self.assertNotContains(self.client.get(endpoint), "private")
        self.assertEqual(self.client.patch(url, {"enabled": "no"}, **kwargs).status_code, 400)
        self.assertEqual(
            self.client.patch(url, {"enabled": False}, **kwargs).json()["state"], "disabled"
        )
        self.assertEqual(
            self.client.post(url + "devices/", {"name": "Desktop"}, **kwargs).status_code, 201
        )
        self.assertEqual(
            self.client.post(url + "actions/", {"action": "enable"}, **kwargs).json()["state"], "enabled"
        )
        self.assertEqual(self.client.patch(url, {"uploaded": 10}, **kwargs).status_code, 400)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 403)
