from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("conversations", "0004_conversationattachment"),
    ]

    operations = [
        migrations.AddField(
            model_name="conversationattachment",
            name="segments",
            field=models.JSONField(blank=True, default=list),
        ),
    ]
