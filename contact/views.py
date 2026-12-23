from django.conf import settings
from django.core.cache import cache
from django.core.mail import send_mail
from django.http import HttpResponse
from django.shortcuts import render
from .forms import ContactForm, MailingListForm
from .models import ContactMessage, MailingListSubscriber

# Hidden field that people never see. Named so autofill leaves it alone; bots fill it anyway
HONEYPOT_FIELD = 'hp_check'

CONTACT_LIMIT = 3          # messages per IP per window
SUBSCRIBE_LIMIT = 5        # sign-ups per IP per window
RATE_WINDOW = 60 * 60      # seconds


def contact(request):
    form = ContactForm()
    mailing_form = MailingListForm()
    return render(request, 'contact/contact.html', {
        'form': form,
        'mailing_form': mailing_form,
    })


def contact_submit(request):
    """HTMX endpoint — returns a partial HTML snippet."""
    if request.method != 'POST':
        return HttpResponse(status=405)

    form = ContactForm(request.POST)

    if request.POST.get(HONEYPOT_FIELD):
        # Keep it flagged as spam, without emailing, and let the bot think it worked
        if form.is_valid() and not _rate_limited(request, 'contact', CONTACT_LIMIT):
            ContactMessage.objects.create(**form.cleaned_data, is_spam=True)
        return render(request, 'partials/contact_success.html')

    if form.is_valid():
        if _rate_limited(request, 'contact', CONTACT_LIMIT):
            form.add_error(None, 'Too many messages sent. Please try again later.')
            return render(request, 'partials/contact_form.html', {'form': form})
        msg = ContactMessage.objects.create(**form.cleaned_data)
        _send_contact_email(msg)
        return render(request, 'partials/contact_success.html')

    return render(request, 'partials/contact_form.html', {'form': form})


def mailing_list_subscribe(request):
    """HTMX endpoint for mailing list signup."""
    if request.method != 'POST':
        return HttpResponse(status=405)

    if request.POST.get(HONEYPOT_FIELD):
        return render(request, 'partials/mailing_list_success.html')

    form = MailingListForm(request.POST)
    if form.is_valid():
        if _rate_limited(request, 'subscribe', SUBSCRIBE_LIMIT):
            form.add_error('email', 'Too many sign-ups. Please try again later.')
            return render(request, 'partials/mailing_list_form.html', {'mailing_form': form})
        email = form.cleaned_data['email']
        name = form.cleaned_data.get('name', '')
        MailingListSubscriber.objects.get_or_create(
            email=email,
            defaults={'name': name},
        )
        return render(request, 'partials/mailing_list_success.html')

    return render(request, 'partials/mailing_list_form.html', {'mailing_form': form})


def _client_ip(request):
    # The site sits behind Cloudflare and nginx, so REMOTE_ADDR is not the visitor
    return (
        request.META.get('HTTP_CF_CONNECTING_IP')
        or request.META.get('HTTP_X_REAL_IP')
        or request.META.get('REMOTE_ADDR', '')
    )


def _rate_limited(request, scope, limit):
    key = f'ratelimit:{scope}:{_client_ip(request)}'
    cache.add(key, 0, RATE_WINDOW)
    try:
        count = cache.incr(key)
    except ValueError:  # expired between add and incr
        cache.set(key, 1, RATE_WINDOW)
        count = 1
    return count > limit


def _send_contact_email(msg: ContactMessage):
    subject = f'[joshsite] {msg.subject}'
    body = (
        f'Name: {msg.name}\n'
        f'Email: {msg.email}\n\n'
        f'{msg.message}'
    )
    send_mail(
        subject,
        body,
        settings.EMAIL_HOST_USER or 'noreply@joshuashneider.com',
        [settings.CONTACT_EMAIL],
        fail_silently=False,
    )
