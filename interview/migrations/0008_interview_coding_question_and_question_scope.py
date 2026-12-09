from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

	dependencies = [
		('interview', '0007_codingassessmentconfig_assessment_mode_and_more'),
	]

	operations = [
		migrations.AddField(
			model_name='codingquestion',
			name='job_role',
			field=models.CharField(blank=True, choices=[('Python Developer', 'Python Developer'), ('Java Developer', 'Java Developer'), ('Web Developer', 'Web Developer'), ('Full Stack Developer', 'Full Stack Developer'), ('Data Analyst', 'Data Analyst'), ('Data Scientist', 'Data Scientist'), ('Machine Learning Engineer', 'Machine Learning Engineer'), ('Software Engineer', 'Software Engineer'), ('Other', 'Other')], default='', max_length=40),
		),
		migrations.AddField(
			model_name='codingquestion',
			name='domain',
			field=models.CharField(blank=True, choices=[('Python', 'Python'), ('Java', 'Java'), ('C', 'C'), ('C++', 'C++'), ('Web Development', 'Web Development'), ('Database', 'Database'), ('Data Science', 'Data Science'), ('Machine Learning', 'Machine Learning'), ('Artificial Intelligence', 'Artificial Intelligence'), ('Software Engineering', 'Software Engineering'), ('General', 'General')], default='', max_length=32),
		),
		migrations.AddField(
			model_name='interview',
			name='coding_question',
			field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='interviews', to='interview.codingquestion'),
		),
	]