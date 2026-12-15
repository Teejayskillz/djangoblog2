# your_app/models.py

from django.db import models
from django.contrib.auth.models import User
from taggit.managers import TaggableManager
from taggit.models import Tag as TaggitTag
from django_resized import ResizedImageField
from django_ckeditor_5.fields import CKEditor5Field
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
import os 
from django.conf import settings
from django.core.files.base import ContentFile
from PIL import Image
from io import BytesIO
from django.contrib.auth.hashers import make_password, check_password, identify_hasher


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    seo_title = models.CharField(max_length=255, blank=True)
    seo_description = models.TextField(blank=True)
    noindex = models.BooleanField(default=False)

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        # Assumes you have a URL pattern named 'category_detail'
        # that takes the category's slug as an argument.
        return reverse('category', kwargs={'slug': self.slug})


class Post(models.Model):
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=200, unique=True)
    seo_title = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        help_text="(e.g., 'Henry Danger S1 EP20 - Series Download'). If left blank, the main title will be used."
    )
    seo_focus_keyphrase = models.CharField(max_length=200, blank=True)
    seo_description = models.TextField(blank=True)
    social_title = models.CharField(max_length=255, blank=True)
    social_description = models.TextField(blank=True)
    social_image = models.URLField(blank=True)
    canonical_url = models.URLField(blank=True)
    noindex = models.BooleanField(default=False)
    nofollow = models.BooleanField(default=False)
    featured_image_alt = models.CharField(max_length=255, blank=True)
    shared_via_email = models.BooleanField(default=False)

    thumbnail = ResizedImageField(
        size=[300, 450],
        quality=85,
        upload_to='thumbnails/',
        blank=True,
        null=True,
        help_text="Upload featured image (recommended size: 300x450px)"
    )
    content = CKEditor5Field('Text', config_name='default')

    excerpt = models.TextField(
        blank=True,
        help_text="A brief summary of the post, used for previews (e.g., on index pages, social media, Telegram)."
    )
    is_password_protected = models.BooleanField(
        default=False,
        help_text="Check if this post is password protected"
    )

    password = models.CharField(
        max_length=200,
        blank=True,
        null=True,
        help_text="Optional password for protected posts"
    )

    views = models.IntegerField(default=0, editable=False)

    enable_downloads = models.BooleanField(
        default=True,
        help_text="Show download section for this post"
    )
    download_section_title = models.CharField(
        max_length=100,
        default="Download Links",
        blank=True
    )
    download_button_text = models.CharField(
        max_length=50,
        default="Download Now",
        blank=True
    )
    download_url = models.URLField(blank=True)
    subtitle_url = models.URLField(blank=True)
    subtitle_button_text = models.CharField(
        max_length=50,
        default="Download Subtitle",
        blank=True
    )

    author = models.ForeignKey(User, on_delete=models.CASCADE, default=2)
    category = models.ForeignKey("Category", on_delete=models.SET_NULL, null=True)
    tags = TaggableManager()
    published_date = models.DateTimeField(
        default=timezone.now,
        help_text="Publication date and time (UTC). Future dates do not publish posts automatically.",
    )
    updated_at = models.DateTimeField(auto_now=True)
    is_published = models.BooleanField(default=True)

    def set_password(self, raw_password):
        """
        Always hash the raw password (or clear it).
        """
        if raw_password:
            self.password = make_password(raw_password)
        else:
            self.password = ""
        self.save(update_fields=["password"])

    def check_password(self, raw_password):
        """
        Safely check password:
        - If no password stored -> fail
        - If stored password is not a valid hash (e.g., plain text) -> fail
        """
        if not self.password:
            return False

        try:
            identify_hasher(self.password)  # raises if not a valid encoded hash
        except Exception:
            return False

        return check_password(raw_password, self.password)

    def save(self, *args, **kwargs):
        from .utils import shorten_url, SHORTENER_ALLOWED_HOSTS, SHORTENER_LEGACY_HOSTS
        from urllib.parse import urlparse

        allowed_hosts = SHORTENER_ALLOWED_HOSTS + SHORTENER_LEGACY_HOSTS

        # Ensure slug is set
        if not self.slug:
            self.slug = slugify(self.title)

        # If post is protected and password is set, ensure it's hashed
        # (covers Django admin saving plain text)
        if self.is_password_protected and self.password:
            try:
                identify_hasher(self.password)  # already hashed
            except Exception:
                self.password = make_password(self.password)  # hash raw text

        def is_shortened(url):
            try:
                host = urlparse(url).netloc.lower()
                return any(host == allowed_host or host.endswith(f".{allowed_host}") for allowed_host in allowed_hosts)
            except Exception:
                return False

        # Shorten main download link
        if self.download_url and not is_shortened(self.download_url):
            self.download_url = shorten_url(self.download_url, self.title)

        # Shorten subtitle link
        if self.subtitle_url and not is_shortened(self.subtitle_url):
            self.subtitle_url = shorten_url(self.subtitle_url, f"{self.title} Subtitle")

        update_fields = kwargs.get('update_fields')
        if self.pk and not self._state.adding and update_fields is None:
            deferred_fields = self.get_deferred_fields()
            kwargs['update_fields'] = {
                field.name
                for field in self._meta.concrete_fields
                if (
                    not field.primary_key
                    and field.name != 'views'
                    and field.attname not in deferred_fields
                )
            }
            update_fields = kwargs['update_fields']
        previous_slug = None
        if self.pk and (update_fields is None or 'slug' in update_fields):
            previous_slug = Post.objects.filter(pk=self.pk).values_list('slug', flat=True).first()
        super().save(*args, **kwargs)
        if previous_slug and previous_slug != self.slug and not Post.objects.filter(slug=previous_slug).exclude(pk=self.pk).exists():
            PostSlugRedirect.objects.update_or_create(old_slug=previous_slug, defaults={'post': self})

    def get_absolute_url(self):
        return reverse("post_detail", kwargs={
            "category": self.category.slug,
            "slug": self.slug
        })

    def __str__(self):
        return self.title

    @property
    def get_page_title(self):
        return self.seo_title if self.seo_title else self.title


class PostRating(models.Model):
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='ratings')
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='post_ratings',
    )
    score = models.PositiveSmallIntegerField()
    voter_key = models.CharField(max_length=80, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['post', 'voter_key'],
                name='core_rating_post_voter_uniq',
            ),
            models.CheckConstraint(
                check=models.Q(score__gte=1, score__lte=5),
                name='core_rating_score_1_5',
            ),
        ]

    def __str__(self):
        return f'{self.score}/5 for {self.post.title}'


class PostSlugRedirect(models.Model):
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='slug_redirects')
    old_slug = models.SlugField(max_length=200, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.old_slug} -> {self.post.slug}'

    
class Comment(models.Model):
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='comments')
    parent = models.ForeignKey(
        'self',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='replies',
    )
    # Logged-in author. Nullable so comments imported/created before the
    # account-based comment system keep working (they fall back to `name`).
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='comments',
        help_text="The logged-in account that wrote this comment (blank for legacy comments).",
    )
    name = models.CharField(max_length=100)
    email = models.EmailField(blank=True)
    comment = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    is_approved = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Comment"
        verbose_name_plural = "Comments"
        indexes = [
            # Public comment list for one post: filter by post + approval, ordered by date.
            models.Index(
                fields=['post', 'is_approved', '-created_at'],
                name='core_comment_post_appr_idx',
            ),
            # Moderation queue: newest comments by approval status.
            models.Index(
                fields=['is_approved', '-created_at'],
                name='core_comment_appr_idx',
            ),
        ]

    def __str__(self):
        return f"Comment by {self.display_name} on {self.post.title}"

    @property
    def display_name(self):
        """Public name shown next to the comment (never the email address)."""
        if self.user_id and self.user:
            return self.user.get_full_name() or self.user.username
        return self.name or "Guest"

    @property
    def is_admin(self):
        """Only authenticated staff accounts receive the public admin badge."""
        return bool(self.user_id and self.user and self.user.is_staff)

    @property
    def avatar_initial(self):
        """First character of the display name, used for the placeholder avatar."""
        for character in self.display_name:
            if character.strip():
                return character.upper()
        return "?"

    @property
    def is_premium(self):
        """
        Whether the commenter currently qualifies as a Premium/VIP member.

        Uses the site's existing entitlement rule (subscriptions.utils.
        user_has_active_subscription) so an expired or revoked subscription
        automatically loses the badge. Never derived from user-editable input.
        Read the queryset with select_related('user__subscription') to keep
        this from issuing a query per comment.
        """
        from subscriptions.utils import user_has_active_subscription

        return bool(self.user_id and user_has_active_subscription(self.user))

    
# from django.db import models # Already imported above

class HomepageSection(models.Model):
    """Admin-configurable sections for homepage"""
    title = models.CharField(max_length=100)
    categories = models.ManyToManyField('Category', blank=True)
    enabled = models.BooleanField(default=True)
    display_order = models.PositiveIntegerField(default=0)
    
    class Meta:
        ordering = ['display_order']
    
    def __str__(self):
        return self.title

class DownloadQuality(models.Model):
    QUALITY_CHOICES = [
        ('360p', 'DOWNLOAD MOVIE [360p]'),
        ('mp3', 'DOWNLOAD MUSIC/MP3'),
        ('ZIP', 'DOWNLOAD FULL ALBUM [ZIP]'),
        ('480p', 'DOWNLOAD MOVIE [480p]'), 
        ('720p', 'DOWNLOAD MOVIE [720p (HD)]'),
        ('1080p', 'DOWNLOAD MOVIE 1080p (FHD)]'),
        ('4K', 'DOWNLOAD [4K (UHD)]'),
        ('EP1', 'DOWNLOAD EPISODE 1'),
        ('EP2', 'DOWNLOAD EPISODE 2'),
        ('EP3', 'DOWNLOAD EPISODE 3'),
        ('EP4', 'DOWNLOAD EPISODE 4'),
        ('EP5', 'DOWNLOAD EPISODE 5'),
        ('EP6', 'DOWNLOAD EPISODE 6'),
        ('EP7', 'DOWNLOAD EPISODE 7'),
        ('EP8', 'DOWNLOAD EPISODE 8'),
        ('EP9', 'DOWNLOAD EPISODE 9'),
        ('EP10', 'DOWNLOAD EPISODE 10'),
        ('EP11', 'DOWNLOAD EPISODE 11'),
        ('EP12', 'DOWNLOAD EPISODE 12'),
        ('EP13', 'DOWNLOAD EPISODE 13'),
        ('EP14', 'DOWNLOAD EPISODE 14'),
        ('EP15', 'DOWNLOAD EPISODE 15'),
        ('EP16', 'DOWNLOAD EPISODE 16'),
        ('EP17', 'DOWNLOAD EPISODE 17'),
        ('EP18', 'DOWNLOAD EPISODE 18'),
        ('EP19', 'DOWNLOAD EPISODE 19'),
        ('EP20', 'DOWNLOAD EPISODE 20'),
        ('EP21', 'DOWNLOAD EPISODE 21'),
        ('EP22', 'DOWNLOAD EPISODE 22'),
        ('EP23', 'DOWNLOAD EPISODE 23'),
        ('EP24', 'DOWNLOAD EPISODE 24'),
        ('EP25', 'DOWNLOAD EPISODE 25'),
        ('EP26', 'DOWNLOAD EPISODE 26'),
        ('EP27', 'DOWNLOAD EPISODE 27'),
        ('EP28', 'DOWNLOAD EPISODE 28'),
        ('EP29', 'DOWNLOAD EPISODE 29'),
        ('EP30', 'DOWNLOAD EPISODE 30'),
        ('EP31', 'DOWNLOAD EPISODE 31'),
        ('EP32', 'DOWNLOAD EPISODE 32'),
        ('EP33', 'DOWNLOAD EPISODE 33'),
        ('EP34', 'DOWNLOAD EPISODE 34'),
        ('EP35', 'DOWNLOAD EPISODE 35'),
        ('EP36', 'DOWNLOAD EPISODE 36'),
        ('EP37', 'DOWNLOAD EPISODE 37'),
        ('EP38', 'DOWNLOAD EPISODE 38'),
        ('EP39', 'DOWNLOAD EPISODE 39'),
        ('EP40', 'DOWNLOAD EPISODE 40'),
    ]
    
    post = models.ForeignKey('Post', on_delete=models.CASCADE, related_name='qualities')
    quality = models.CharField(max_length=10, choices=QUALITY_CHOICES)
    download_url = models.URLField()
    download_count = models.PositiveIntegerField(default=0)
    is_premium = models.BooleanField(default=False)

    # --- per-row upload configuration (additive; existing rows keep defaults) ---
    class FilenameMode(models.TextChoices):
        AUTO = "auto", "Automatic"
        MANUAL = "manual", "Manual"

    class ProcessingStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        QUEUED = "queued", "Queued"
        DOWNLOADING = "downloading", "Downloading"
        UPLOADING = "uploading", "Uploading"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    source_url = models.CharField(
        max_length=1000,
        blank=True,
        default="",
        help_text="The direct URL that was queued. Kept so a retry does not need re-pasting.",
    )
    filename_mode = models.CharField(
        max_length=10, choices=FilenameMode.choices, default=FilenameMode.AUTO
    )
    requested_filename = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Used when filename_mode is Manual. The extension is corrected automatically.",
    )
    processing_status = models.CharField(
        max_length=20,
        choices=ProcessingStatus.choices,
        default=ProcessingStatus.PENDING,
        db_index=True,
    )
    progress_percent = models.PositiveSmallIntegerField(default=0)
    processing_error = models.TextField(blank=True, default="")
    job_public_id = models.CharField(max_length=40, blank=True, default="", db_index=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    QUALITY_SHORT_LABELS = {
        "360p": "360p",
        "480p": "480p",
        "720p": "720p HD",
        "1080p": "1080p FHD",
        "4K": "4K UHD",
        "mp3": "MP3",
        "ZIP": "ZIP",
    }

    @property
    def quality_short_label(self) -> str:
        """Compact label used in filenames and the status list."""
        if self.quality in self.QUALITY_SHORT_LABELS:
            return self.QUALITY_SHORT_LABELS[self.quality]
        if self.quality.startswith("EP"):
            return f"Episode {self.quality[2:]}"
        return self.quality

    @property
    def is_processed(self) -> bool:
        return self.processing_status == self.ProcessingStatus.COMPLETED

    def __str__(self):
        return f"{self.get_quality_display()} — {self.download_url[:60]}"

class Subtitle(models.Model):
    post = models.ForeignKey('Post', on_delete=models.CASCADE, related_name='subtitles')
    language = models.CharField(max_length=50)
    download_url = models.URLField()
    is_auto_generated = models.BooleanField(default=False)
    download_count = models.PositiveIntegerField(default=0)
class MyCustomTag(TaggitTag):
    class Meta:
        proxy = True # This is correct

    def get_absolute_url(self):
        # This is perfect. It will work once the URL pattern is fixed.
        return reverse('tag_detail', kwargs={'slug': self.slug})
class Page(models.Model):
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=200, unique=True)
    content = CKEditor5Field('Content', config_name='default')
    seo_title = models.CharField(max_length=255, blank=True)
    seo_description = models.TextField(blank=True)
    canonical_url = models.URLField(blank=True)
    noindex = models.BooleanField(default=False)
    nofollow = models.BooleanField(default=False)
    published_date = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_published = models.BooleanField(default=True)

    def get_absolute_url(self):
        return reverse('page_view', kwargs={'slug': self.slug})

    class Meta:
        ordering = ['-published_date']
        verbose_name = "Page"
        verbose_name_plural = "Pages"

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.title)
        update_fields = kwargs.get('update_fields')
        previous_slug = None
        if self.pk and (update_fields is None or 'slug' in update_fields):
            previous_slug = Page.objects.filter(pk=self.pk).values_list('slug', flat=True).first()
        super().save(*args, **kwargs)
        if (
            previous_slug and previous_slug != self.slug
            and not Page.objects.filter(slug=previous_slug).exclude(pk=self.pk).exists()
            and not Post.objects.filter(slug=previous_slug).exists()
        ):
            PageSlugRedirect.objects.update_or_create(old_slug=previous_slug, defaults={'page': self})


class PageSlugRedirect(models.Model):
    page = models.ForeignKey(Page, on_delete=models.CASCADE, related_name='slug_redirects')
    old_slug = models.SlugField(max_length=200, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.old_slug} -> {self.page.slug}'


class Media(models.Model):
    title = models.CharField(max_length=200)
    file = models.FileField(upload_to='media/') # Original file (optional for thumbnails)
    thumbnail = models.ImageField(upload_to='thumbnails/', blank=True, null=True) # Field for the thumbnail
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        if self.file:
            return self.file.url
        # If no main file, but a thumbnail exists, you might link to the thumbnail
        elif self.thumbnail:
            return self.thumbnail.url
        return '#'


    def save(self, *args, **kwargs):
        # Retrieve the original instance to compare file changes before the current save modifies it.
        # This helps determine if the 'file' field has truly changed for an existing object.
        original_file_path = None
        original_thumbnail_path = None
        if self.pk: # If it's an existing instance
            try:
                original_instance = Media.objects.get(pk=self.pk)
                original_file_path = original_instance.file.name if original_instance.file else None
                original_thumbnail_path = original_instance.thumbnail.name if original_instance.thumbnail else None
            except Media.DoesNotExist:
                pass # New instance, no original to compare with

        # Perform the first save to ensure files are uploaded and we have a PK for new instances.
        super().save(*args, **kwargs)

        # Determine if the main 'file' has changed
        current_file_path = self.file.name if self.file else None
        file_changed = (original_file_path != current_file_path)

        # --- Thumbnail Generation/Management Logic ---

        # Case 1: An image is uploaded to the 'file' field.
        if self.file and self.file.name.lower().endswith(('.png', '.jpg', '.jpeg', '.gif')):
            # Condition for auto-generating/regenerating thumbnail:
            # 1. The 'thumbnail' field is currently empty (or was cleared by the user).
            # OR 2. The main 'file' has changed, and the existing thumbnail was previously auto-generated.
            #    (We assume any thumbnail not in 'thumbnails/' or matching generated pattern is manual)
            
            # Check if the current thumbnail points to a path we'd generate.
            # This is a heuristic, adjust if your manual upload process uses very similar names.
            is_auto_generated_thumb = self.thumbnail and \
                                      self.thumbnail.name.startswith('thumbnails/') and \
                                      '_thumb' in self.thumbnail.name

            if not self.thumbnail or (file_changed and is_auto_generated_thumb):
                try:
                    img = Image.open(self.file.path)
                    img.thumbnail((128, 128))

                    thumb_io = BytesIO()
                    file_extension = os.path.splitext(self.file.name)[1].lower()
                    img_format = 'JPEG' # Default
                    if file_extension in ('.png',): img_format = 'PNG'
                    elif file_extension in ('.gif',): img_format = 'GIF'

                    img.save(thumb_io, format=img_format)

                    # Construct a unique thumbnail name for auto-generation
                    base_name = os.path.splitext(os.path.basename(self.file.name))[0]
                    from datetime import datetime
                    unique_suffix = datetime.now().strftime("_%Y%m%d%H%M%S")
                    thumbnail_name = f"{base_name}{unique_suffix}_auto_thumb{file_extension}" # Added '_auto' for clarity

                    # Delete old auto-generated thumbnail if it exists and a new one is being generated
                    if original_thumbnail_path and '_auto_thumb' in original_thumbnail_path: # Ensure it's an auto-gen one
                        if os.path.exists(os.path.join(settings.MEDIA_ROOT, original_thumbnail_path)):
                            os.remove(os.path.join(settings.MEDIA_ROOT, original_thumbnail_path))
                        # Note: We don't call self.thumbnail.delete() here, as we are about to set a new one.

                    # Assign the new generated thumbnail
                    self.thumbnail.save(thumbnail_name, ContentFile(thumb_io.getvalue()), save=False)
                    super().save(update_fields=['thumbnail']) # Save only the thumbnail field

                except Exception as e:
                    print(f"Error generating thumbnail for {self.file.name}: {e}")
                    # If generation fails, ensure the thumbnail field is cleared if it was trying to generate
                    # and was previously empty.
                    if not self.thumbnail and not original_thumbnail_path:
                        self.thumbnail = None
                        super().save(update_fields=['thumbnail'])


        # Case 2: The 'file' field is not an image, or it's empty.
        # If the 'file' is not an image (e.g., PDF, video), or no 'file' is uploaded,
        # ensure no auto-generated thumbnail persists.
        elif file_changed or (not self.file and original_file_path):
            # If the original file was an image and had an auto-generated thumbnail, remove it.
            if original_thumbnail_path and '_auto_thumb' in original_thumbnail_path:
                if os.path.exists(os.path.join(settings.MEDIA_ROOT, original_thumbnail_path)):
                    os.remove(os.path.join(settings.MEDIA_ROOT, original_thumbnail_path))
                self.thumbnail.delete(save=False) # Clear the field value
                super().save(update_fields=['thumbnail']) # Persist change

        # No need for a final super().save(*args, **kwargs) outside, as we either call it with update_fields
        # or the initial super().save() was sufficient.\

class Subscriber(models.Model):
    email = models.EmailField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)        

    def __str__(self):
        return self.email 


class SiteSetting(models.Model):
    """
    Editable site configuration (name, tagline, etc.) managed via admin panel.
    Singleton pattern - ensures only one settings row exists.
    """
    site_name = models.CharField(
        max_length=100,
        default="Nzdworld",
        help_text="The display name of the site (e.g. Nzdworld)."
    )
    tagline = models.CharField(
        max_length=255,
        default="Movies Update & Entertainment Media",
        help_text="Site tagline displayed in the header."
    )

    class Meta:
        verbose_name = "Site Setting"
        verbose_name_plural = "Site Settings"

    def __str__(self):
        return f"{self.site_name} Settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)
        from django.core.cache import cache
        cache.delete('cc:site_setting:v1')

    @classmethod
    def get_settings(cls):
        from django.core.cache import cache
        cached = cache.get('cc:site_setting:v1')
        if cached is not None:
            return cached
        try:
            setting, _ = cls.objects.get_or_create(
                pk=1,
                defaults={
                    'site_name': 'Nzdworld',
                    'tagline': 'Movies Update & Entertainment Media'
                }
            )
        except Exception:
            # Fallback before migration or in unexpected state
            return cls(site_name='Nzdworld', tagline='Movies Update & Entertainment Media')
        cache.set('cc:site_setting:v1', setting, 300)
        return setting 


# ---------------------------------------------------------------------------
# Optional External Link Generator integration (WordPress handoff).
#
# The models live in their own module to keep this file readable, but they are
# imported here so they belong to the existing `core` app (no INSTALLED_APPS or
# migration-graph changes beyond the new migration).
# ---------------------------------------------------------------------------
from .external_link_models import (  # noqa: E402,F401  (imported for Django model discovery)
    ExternalLinkConfig,
    ExternalLinkEvent,
    ExternalLinkNonce,
    ExternalLinkSession,
)
