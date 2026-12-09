from django.core.management.base import BaseCommand
from django.db import transaction

from interview.models import Question


QUESTION_DATA = [
	('What is the difference between a list and a tuple in Python?', 'Technical', 'Python', 'Medium', 'Python Developer'),
	('What are Python decorators, and when would you use one?', 'Technical', 'Python', 'Medium', 'Python Developer'),
	('How does exception handling work in Python?', 'Technical', 'Python', 'Medium', 'Python Developer'),
	('What is the difference between an iterator and a generator in Python?', 'Technical', 'Python', 'Medium', 'Python Developer'),
	('How do context managers help manage resources in Python?', 'Technical', 'Python', 'Medium', 'Python Developer'),
	('What is a primary key, and why is it used in a relational database?', 'Technical', 'Database', 'Easy', 'Data Analyst'),
	('What is a foreign key, and how does it maintain data integrity?', 'Technical', 'Database', 'Easy', 'Data Analyst'),
	('How does an INNER JOIN differ from a LEFT JOIN in SQL?', 'Technical', 'Database', 'Medium', 'Data Analyst'),
	('What is the difference between HTML and CSS?', 'Technical', 'Web Development', 'Easy', 'Web Developer'),
	('What is an API, and how does a web application use one?', 'Technical', 'Software Engineering', 'Medium', 'Software Engineer'),
	('What are the main stages in a typical software development life cycle?', 'Technical', 'General', 'Easy', 'General'),
	('How does a Python dictionary find a value from its key?', 'Technical', 'Python', 'Medium', 'Python Developer'),
	('When would you use a set instead of a list in Python?', 'Technical', 'Python', 'Easy', 'Python Developer'),
	('What does a database transaction do, and what do ACID properties describe?', 'Technical', 'Database', 'Medium', 'Data Analyst'),
	('How would you test a REST API endpoint before releasing a change?', 'Technical', 'Software Engineering', 'Medium', 'Software Engineer'),
	('Tell me about yourself and the experiences most relevant to this role.', 'HR', 'General', 'Easy', 'General'),
	('What strengths would you bring to this position?', 'HR', 'General', 'Easy', 'General'),
	('What is one professional weakness you are actively working to improve?', 'HR', 'General', 'Medium', 'General'),
	('Why should we hire you for this role?', 'HR', 'General', 'Medium', 'General'),
	('Why do you want to join our company?', 'HR', 'General', 'Easy', 'General'),
	('Where do you see your career in five years?', 'HR', 'General', 'Easy', 'General'),
	('Why did you choose your field of study or work?', 'HR', 'General', 'Easy', 'General'),
	('How do you stay effective when work becomes stressful?', 'HR', 'General', 'Medium', 'General'),
	('What motivates you to do your best work?', 'HR', 'General', 'Easy', 'General'),
	('What interests you most about this position?', 'HR', 'General', 'Easy', 'General'),
	('What kind of work environment helps you do your best work?', 'HR', 'General', 'Easy', 'General'),
	('How do you prefer to receive feedback from a manager?', 'HR', 'General', 'Easy', 'General'),
	('Which professional accomplishment are you most proud of, and why?', 'HR', 'General', 'Medium', 'General'),
	('What are you looking for in your next professional opportunity?', 'HR', 'General', 'Easy', 'General'),
	('How do you decide which skills to develop next in your career?', 'HR', 'General', 'Medium', 'General'),
	('Tell me about a difficult project you worked on and how you approached it.', 'Behavioral', 'Software Engineering', 'Medium', 'Software Engineer'),
	('Describe a time you solved a difficult problem using evidence or analysis.', 'Behavioral', 'Data Science', 'Medium', 'Data Scientist'),
	('Tell me about a time you worked with others to deliver a shared goal.', 'Behavioral', 'General', 'Easy', 'General'),
	('Describe a disagreement with a teammate and how you resolved it.', 'Behavioral', 'General', 'Medium', 'General'),
	('Tell me about a mistake you made at work or school and what you learned.', 'Behavioral', 'General', 'Easy', 'General'),
	('Describe a time you delivered quality work under a tight deadline.', 'Behavioral', 'General', 'Medium', 'General'),
	('Tell me about a time you took the lead without being asked.', 'Behavioral', 'General', 'Medium', 'General'),
	('Describe a time you had to learn a new tool or skill quickly.', 'Behavioral', 'General', 'Easy', 'General'),
	('Tell me about a challenging academic or technical project you completed.', 'Behavioral', 'Software Engineering', 'Medium', 'Software Engineer'),
	('Describe a time you received critical feedback and how you used it.', 'Behavioral', 'General', 'Medium', 'General'),
	('Tell me about a time you took initiative to improve a process.', 'Behavioral', 'General', 'Medium', 'General'),
	('Describe a time you adapted when your priorities changed unexpectedly.', 'Behavioral', 'General', 'Medium', 'General'),
	('Tell me about a time you used data to support an important decision.', 'Behavioral', 'Data Science', 'Medium', 'Data Scientist'),
	('Describe a time you had to balance competing expectations from others.', 'Behavioral', 'General', 'Hard', 'General'),
	('Tell me about a time you helped a colleague learn a new skill.', 'Behavioral', 'General', 'Medium', 'General'),
	('What would you do if you were assigned a task but the requirements were unclear?', 'Situational', 'Software Engineering', 'Medium', 'Software Engineer'),
	('How would you respond if a teammate repeatedly missed agreed deadlines?', 'Situational', 'General', 'Medium', 'General'),
	('How would you prioritize several tasks that are all marked urgent?', 'Situational', 'General', 'Medium', 'General'),
	('What would you do if you discovered a defect just before a release deadline?', 'Situational', 'Software Engineering', 'Hard', 'Software Engineer'),
	('How would you handle a customer who is unhappy with a technical solution?', 'Situational', 'General', 'Medium', 'General'),
	('What would you do if you disagreed with your manager about an implementation?', 'Situational', 'General', 'Medium', 'General'),
	('How would you investigate an unexpected failure in a production system?', 'Situational', 'Software Engineering', 'Hard', 'Software Engineer'),
	('How would you respond if you did not know an answer during an interview?', 'Situational', 'General', 'Easy', 'General'),
	('What steps would you take to resolve a conflict within your team?', 'Situational', 'General', 'Medium', 'General'),
	('How would you adapt your plan if project requirements changed mid-development?', 'Situational', 'Software Engineering', 'Medium', 'Software Engineer'),
	('What would you do if a requested feature had little time allocated for testing?', 'Situational', 'Software Engineering', 'Medium', 'Software Engineer'),
	('How would you respond if a production issue appeared just before a planned release?', 'Situational', 'Software Engineering', 'Hard', 'Software Engineer'),
	('What would you do if a teammate asked for feedback on work that needs improvement?', 'Situational', 'General', 'Medium', 'General'),
	('How would you decide whether a project risk should be escalated to a manager?', 'Situational', 'General', 'Medium', 'General'),
	('What would you do after realizing your estimate will miss an agreed deadline?', 'Situational', 'General', 'Medium', 'General'),
]


class Command(BaseCommand):
	help = 'Add the starter interview questions to the question bank without duplicates.'

	def handle(self, *args, **options):
		already_present = Question.objects.count()
		added = 0

		with transaction.atomic():
			for question_text, category, domain, difficulty, job_role in QUESTION_DATA:
				_, created = Question.objects.get_or_create(
					question_text=question_text,
					defaults={
						'category': category,
						'domain': domain,
						'difficulty': difficulty,
						'job_role': job_role,
						'source': Question.Source.QUESTION_BANK,
					},
				)
				added += int(created)

		self.stdout.write(f'Questions already present: {already_present}')
		self.stdout.write(f'Questions added: {added}')
		if added:
			self.stdout.write(self.style.SUCCESS('Question bank setup completed successfully.'))
		else:
			self.stdout.write(self.style.SUCCESS('No duplicate questions created.'))