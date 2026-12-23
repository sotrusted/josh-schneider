from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import ContactMessage, MailingListSubscriber
from .views import CONTACT_LIMIT, SUBSCRIBE_LIMIT

VALID_CONTACT = {
    'name': 'Ada',
    'email': 'ada@example.com',
    'subject': 'Hello',
    'message': 'Hi there',
}


@override_settings(
    CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}},
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
)
class ContactSpamProtectionTests(TestCase):
    def setUp(self):
        cache.clear()

    def post_contact(self, data, ip='1.2.3.4'):
        return self.client.post(reverse('contact_submit'), data, HTTP_CF_CONNECTING_IP=ip)

    def test_valid_message_is_saved_and_emailed(self):
        r = self.post_contact(VALID_CONTACT)
        self.assertContains(r, 'Message sent.')
        self.assertEqual(ContactMessage.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 1)

    def test_form_renders_honeypot(self):
        r = self.client.get(reverse('contact'))
        self.assertContains(r, 'name="hp_check"')
        self.assertNotContains(r, 'name="website"')

    def test_honeypot_saves_as_spam_without_email(self):
        r = self.post_contact({**VALID_CONTACT, 'hp_check': 'https://spam.example'})
        self.assertContains(r, 'Message sent.')
        msg = ContactMessage.objects.get()
        self.assertTrue(msg.is_spam)
        self.assertEqual(len(mail.outbox), 0)

    def test_honeypot_flood_is_capped(self):
        for _ in range(CONTACT_LIMIT + 3):
            self.post_contact({**VALID_CONTACT, 'hp_check': 'x'})
        self.assertEqual(ContactMessage.objects.count(), CONTACT_LIMIT)

    def test_real_messages_are_not_spam(self):
        self.post_contact(VALID_CONTACT)
        self.assertFalse(ContactMessage.objects.get().is_spam)

    def test_rate_limit_blocks_after_limit(self):
        for _ in range(CONTACT_LIMIT):
            self.assertContains(self.post_contact(VALID_CONTACT), 'Message sent.')
        r = self.post_contact(VALID_CONTACT)
        self.assertContains(r, 'Too many messages sent')
        self.assertEqual(ContactMessage.objects.count(), CONTACT_LIMIT)

    def test_rate_limit_is_per_ip(self):
        for _ in range(CONTACT_LIMIT):
            self.post_contact(VALID_CONTACT, ip='1.2.3.4')
        self.assertContains(self.post_contact(VALID_CONTACT, ip='5.6.7.8'), 'Message sent.')

    def test_invalid_submissions_do_not_count(self):
        for _ in range(CONTACT_LIMIT + 2):
            self.post_contact({**VALID_CONTACT, 'email': 'not-an-email'})
        self.assertContains(self.post_contact(VALID_CONTACT), 'Message sent.')

    def test_mailing_list_honeypot_and_limit(self):
        url = reverse('mailing_list_subscribe')
        self.client.post(url, {'email': 'bot@example.com', 'hp_check': 'x'}, HTTP_CF_CONNECTING_IP='9.9.9.9')
        self.assertEqual(MailingListSubscriber.objects.count(), 0)

        for i in range(SUBSCRIBE_LIMIT):
            self.client.post(url, {'email': f'p{i}@example.com'}, HTTP_CF_CONNECTING_IP='9.9.9.9')
        r = self.client.post(url, {'email': 'late@example.com'}, HTTP_CF_CONNECTING_IP='9.9.9.9')
        self.assertContains(r, 'Too many sign-ups')
        self.assertEqual(MailingListSubscriber.objects.count(), SUBSCRIBE_LIMIT)
