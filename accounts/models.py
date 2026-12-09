from django.conf import settings
from django.db import models
import uuid


class UserProfile(models.Model):
	user = models.OneToOneField(
		settings.AUTH_USER_MODEL,
		on_delete=models.CASCADE,
		related_name='profile',
	)
	full_name = models.CharField(max_length=150)
	attempt_count = models.PositiveSmallIntegerField(default=0)
	attempt_cycle_id = models.UUIDField(default=uuid.uuid4, editable=False)
	locked_at = models.DateTimeField(blank=True, null=True)
	unlock_at = models.DateTimeField(blank=True, null=True)
	created_at = models.DateTimeField(auto_now_add=True)
	updated_at = models.DateTimeField(auto_now=True)

	def __str__(self):
		return f'{self.full_name} ({self.user.username})'
from django.db import models

# Create your models here.
