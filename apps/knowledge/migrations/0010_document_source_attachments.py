# Generated for Stage B multiple attachment provenance

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('conversations', '0005_conversationattachment_segments'),
        ('knowledge', '0009_chunk_provenance_document_ingestion_mode_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='document',
            name='source_attachments',
            field=models.ManyToManyField(
                blank=True,
                help_text='All conversation attachments that promoted or reference this knowledge document.',
                related_name='persisted_knowledge_documents',
                to='conversations.conversationattachment',
            ),
        ),
    ]
