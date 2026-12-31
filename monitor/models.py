from django.db import models
from django.conf import settings

class AccessConcentrator(models.Model):
    name = models.CharField(max_length=50)
    ip_address = models.GenericIPAddressField()
    username = models.CharField(max_length=100)
    password = models.CharField(max_length=255, null=True, blank=True)
    encrypted_password = models.TextField(null=True, blank=True)
    enabled = models.BooleanField(default=True)
    
    def __str__(self):
        return self.name

class PPPoESession(models.Model):
    username = models.CharField(max_length=100)
    ac = models.ForeignKey(AccessConcentrator, on_delete=models.CASCADE)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    mac_address = models.CharField(max_length=50, null=True, blank=True)
    connected_at = models.DateTimeField(null=True, blank=True)
    disconnected_at = models.DateTimeField(null=True, blank=True)
    active = models.BooleanField(default=True)
    class Meta:
        indexes = [models.Index(fields=["ac", "active"])]
    def __str__(self):
        return self.username

class PPPoEEvent(models.Model):
    LOGIN = "LOGIN"
    LOGOUT = "LOGOUT"
    CONNECTION = "CONNECTED"
    AUTH_FAILURE = "AUTH_FAILURE"
    OTHER = "OTHER"

    EVENT_TYPES = [
        (LOGIN, "Login"),
        (LOGOUT, "Logout"),
        (CONNECTION, "Connection"),
        (AUTH_FAILURE, "Authentication Failure"),
        (OTHER, "Other"),
    ]
    username = models.CharField(max_length=100, null=True, blank=True)
    ac = models.ForeignKey(AccessConcentrator, on_delete=models.CASCADE)
    event_type = models.CharField(max_length=20, choices=EVENT_TYPES)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    mac_address = models.CharField(max_length=50, null=True, blank=True)
    raw_message = models.TextField(null=True, blank=True)
    log_hash = models.CharField(max_length=64, unique=True, null=True, blank=True)
    timestamp = models.DateTimeField()
    class Meta:
        indexes = [models.Index(fields=["timestamp"])]
    def __str__(self):
        return (
            f"{self.ac.name} - "
            f"{self.username or 'UNKNOWN'} - "
            f"{self.event_type}"
        )

class PPPoEClient(models.Model):
    username = models.CharField(max_length=100)
    mac_address = models.CharField(max_length=50)
    ac = models.ForeignKey(AccessConcentrator, on_delete=models.CASCADE)
    olt_interface = models.CharField(max_length=255, null=True, blank=True)
    olt_name = models.CharField(max_length=100, null=True, blank=True)
    connection_type = models.CharField(max_length=50, null=True, blank=True)
    connection_name = models.CharField(max_length=150, null=True, blank=True)
    connection_interface = models.CharField(max_length=255, null=True, blank=True)
    first_seen = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(auto_now=True)
    is_disconnected = models.BooleanField(default=False)
    class Meta:
        indexes = [models.Index(fields=["ac", "username"]), models.Index(fields=["username"])]
    def __str__(self):
        return f"{self.username} - {self.mac_address}"

class PPPoETrafficHistory(models.Model):
    client = models.ForeignKey(
        PPPoEClient,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="traffic_history",
    )
    ac = models.ForeignKey(
        AccessConcentrator,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="pppoe_traffic_history",
    )
    interface_name = models.CharField(max_length=255)
    timestamp = models.DateTimeField(auto_now_add=True)
    tx_bits_per_second = models.BigIntegerField(default=0)
    rx_bits_per_second = models.BigIntegerField(default=0)
    tx_packets_per_second = models.BigIntegerField(default=0)
    rx_packets_per_second = models.BigIntegerField(default=0)
    fp_tx_bits_per_second = models.BigIntegerField(default=0)
    fp_rx_bits_per_second = models.BigIntegerField(default=0)
    fp_tx_packets_per_second = models.BigIntegerField(default=0)
    fp_rx_packets_per_second = models.BigIntegerField(default=0)
    tx_drops_per_second = models.BigIntegerField(default=0)
    rx_drops_per_second = models.BigIntegerField(default=0)
    tx_queue_drops_per_second = models.BigIntegerField(default=0)
    tx_errors_per_second = models.BigIntegerField(default=0)
    rx_errors_per_second = models.BigIntegerField(default=0)

    class Meta:
        ordering = ["timestamp"]
        indexes = [
            models.Index(fields=["client", "timestamp"]),
            models.Index(fields=["timestamp"]),
        ]

    def __str__(self):
        return f"{self.interface_name} - {self.timestamp}"

class UserProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    profile_picture = models.ImageField(
        upload_to="profile_pictures/",
        blank=True,
        null=True,
    )

    def __str__(self):
        return f"{self.user.username}'s profile"


class PPPoEClientPlanMemory(models.Model):
    username = models.CharField(max_length=100)
    ac = models.ForeignKey(
        AccessConcentrator,
        on_delete=models.CASCADE,
        related_name="client_plan_memories",
    )

    plan_name = models.CharField(max_length=50)
    plan_version = models.CharField(
        max_length=10,
        null=True,
        blank=True,
    )
    bandwidth_mbps = models.PositiveIntegerField(default=0)

    last_detected_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["username", "ac"],
                name="unique_pppoe_client_plan_memory",
            )
        ]

    def __str__(self):
        return f"{self.username} - {self.plan_name}"

class ApiActivityLog(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    endpoint = models.CharField(max_length=200)
    ip_address = models.CharField(max_length=45, blank=True)
    status_code = models.PositiveSmallIntegerField()
    clients_returned = models.PositiveIntegerField(default=0)
    user_agent = models.CharField(max_length=200, blank=True)
    duration_ms = models.PositiveIntegerField(default=0)
    size_kb = models.FloatField(default=0)
    parameters = models.CharField(max_length=200, blank=True)
    key_sent_by = models.CharField(max_length=10, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.endpoint} - {self.status_code}"

class BlockedIP(models.Model):
    ip_address = models.GenericIPAddressField(unique=True)
    reason = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.ip_address