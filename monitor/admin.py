
from django.contrib import admin
from django import forms
from .models import AccessConcentrator, PPPoESession, PPPoEEvent, ApiActivityLog, BlockedIP
from .crypto import encrypt_password


class AccessConcentratorAdminForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.fields["password"].required = True
    password = forms.CharField(
        required=False,
        widget=forms.PasswordInput(
            render_value=False,
            attrs={"autocomplete": "new-password"}
        ),
        help_text="Enter a new password only if you want to change the existing one."
    )

    class Meta:
        model = AccessConcentrator
        fields = ("name", "ip_address", "username", "password", "enabled")

    def save(self, commit=True):
        instance = super().save(commit=False)
        new_password = self.cleaned_data.get("password")

        if new_password:
            instance.encrypted_password = encrypt_password(new_password)

        # Never store the plaintext password in the database.
        instance.password = ""

        if commit:
            instance.save()
            self.save_m2m()

        return instance


@admin.register(AccessConcentrator)
class AccessConcentratorAdmin(admin.ModelAdmin):
    form = AccessConcentratorAdminForm

    list_display = ("name", "ip_address", "username", "enabled")
    list_filter = ("enabled",)
    search_fields = ("name", "ip_address", "username")
    readonly_fields = ()

    fieldsets = (
        ("AC Configuration", {
            "fields": (
                "name",
                "ip_address",
                "username",
                "password",
                "enabled",
            )
        }),
    )

@admin.register(ApiActivityLog)
class ApiActivityLogAdmin(admin.ModelAdmin):
    list_display = (
        "created_at", "endpoint", "ip_address", "is_blocked", "status_code",
        "clients_returned", "duration_ms", "size_kb", "key_sent_by",
    )
    readonly_fields = ("created_at",)
    list_filter = ("status_code", "endpoint", "created_at")
    search_fields = ("ip_address",)
    actions = ["block_ips", "unblock_ips"]

    @admin.display(description="Blocked", boolean=True)
    def is_blocked(self, obj):
        return obj.ip_address in set(
            BlockedIP.objects.values_list("ip_address", flat=True)
        )

    @admin.action(description="Unblock the IP address of selected logs")
    def unblock_ips(self, request, queryset):
        ips = [log.ip_address for log in queryset if log.ip_address]
        removed, _ = BlockedIP.objects.filter(ip_address__in=ips).delete()
        self.message_user(request, f"Unblocked {removed} IP address(es).")

    @admin.action(description="Block the IP address of selected logs")
    def block_ips(self, request, queryset):
        ips = {log.ip_address for log in queryset if log.ip_address}
        for ip in ips:
            BlockedIP.objects.get_or_create(ip_address=ip)
        self.message_user(request, f"Blocked {len(ips)} IP address(es).")

    # Logs are read-only.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
@admin.register(BlockedIP)
class BlockedIPAdmin(admin.ModelAdmin):
    list_display = ("ip_address", "reason", "created_at")
    search_fields = ("ip_address",)
admin.site.register(PPPoESession)
admin.site.register(PPPoEEvent)
