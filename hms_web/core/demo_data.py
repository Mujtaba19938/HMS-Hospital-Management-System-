"""Fictional names and lists used by the seed_demo command. Nothing here is real."""

FIRST_MALE = ['Ali', 'Omar', 'Hamza', 'Bilal', 'Usman', 'Zain', 'Hassan', 'Faisal', 'Saad', 'Danish', 'Imran',
              'Junaid', 'Kashif', 'Raza', 'Tariq', 'Waqar', 'Yasir', 'Adeel', 'Noman', 'Shahid']
FIRST_FEMALE = ['Sara', 'Ayesha', 'Fatima', 'Hina', 'Zara', 'Maryam', 'Nida', 'Sana', 'Rabia', 'Iqra', 'Mahnoor',
                'Laiba', 'Areeba', 'Komal', 'Anum', 'Bushra', 'Samina', 'Farah', 'Hafsa', 'Noor']
LAST_NAMES = ['Khan', 'Ahmed', 'Raza', 'Baig', 'Noor', 'Shah', 'Malik', 'Hussain', 'Iqbal', 'Siddiqui', 'Farooq',
              'Ansari', 'Qureshi', 'Mirza', 'Sheikh', 'Butt', 'Chaudhry', 'Rizvi', 'Javed', 'Memon']
CITIES = ['Karachi', 'Lahore', 'Islamabad', 'Quetta', 'Peshawar', 'Hyderabad', 'Faisalabad', 'Multan']

# (name, specialization, consultation fee, working days). The third doctor is inactive, as in the notebook.
DOCTORS = [
    ('Dr. Ayesha Malik', 'Cardiology', 1500, 'Mon,Wed,Fri'),
    ('Dr. Bilal Hussain', 'Pediatrics', 1000, 'Mon,Tue,Thu'),
    ('Dr. Sana Iqbal', 'Dermatology', 1200, 'Tue,Thu,Sat'),
    ('Dr. Imran Shah', 'Orthopedics', 1800, 'Mon,Wed,Thu,Fri'),
    ('Dr. Hira Siddiqui', 'Gynecology', 1600, 'Mon,Tue,Wed,Thu,Fri'),
    ('Dr. Omar Farooq', 'General Medicine', 800, 'Mon,Tue,Wed,Thu,Fri,Sat'),
    ('Dr. Nadia Khan', 'Neurology', 2000, 'Tue,Wed,Fri'),
    ('Dr. Kamran Ali', 'ENT', 1100, 'Mon,Thu,Sat'),
]
INACTIVE_DOCTOR_INDEX = 2
SLOT_POOL = ['09:00', '09:30', '10:00', '10:30', '11:00', '11:30', '12:00', '14:00', '14:30', '15:00', '15:30', '16:00']

# (name, category, unit price). Some entries are made expired, soon-to-expire or low on stock on purpose.
MEDICINES = [
    ('Paracetamol 500mg', 'Analgesic', 5.0), ('Ibuprofen 400mg', 'Analgesic', 8.0),
    ('Amoxicillin 250mg', 'Antibiotic', 12.5), ('Azithromycin 500mg', 'Antibiotic', 35.0),
    ('Ciprofloxacin 500mg', 'Antibiotic', 22.0), ('Metformin 500mg', 'Antidiabetic', 6.0),
    ('Amlodipine 5mg', 'Antihypertensive', 9.0), ('Atorvastatin 20mg', 'Statin', 14.0),
    ('Omeprazole 20mg', 'Antacid', 7.5), ('Cetirizine 10mg', 'Antihistamine', 4.0),
    ('Salbutamol Inhaler', 'Respiratory', 180.0), ('Cough Syrup 100ml', 'Syrup', 80.0),
    ('Vitamin C 500mg', 'Supplement', 2.0), ('Vitamin D3 1000IU', 'Supplement', 11.0),
    ('ORS Sachet', 'Rehydration', 3.5), ('Diclofenac Gel 30g', 'Topical', 95.0),
    ('Hydrocortisone Cream', 'Topical', 60.0), ('Insulin Glargine', 'Antidiabetic', 1250.0),
    ('Aspirin 75mg', 'Antiplatelet', 3.0), ('Loratadine 10mg', 'Antihistamine', 5.5),
    ('Pantoprazole 40mg', 'Antacid', 13.0), ('Losartan 50mg', 'Antihypertensive', 10.5),
    ('Prednisolone 5mg', 'Steroid', 6.5), ('Folic Acid 5mg', 'Supplement', 2.5),
    ('Ferrous Sulfate 200mg', 'Supplement', 4.5), ('Domperidone 10mg', 'Antiemetic', 7.0),
    ('Gentamicin Eye Drops', 'Ophthalmic', 75.0), ('Normal Saline 500ml', 'IV Fluid', 120.0),
]
EXPIRED_MEDICINES = {18, 19}                 # Aspirin, Loratadine: expired a few days ago
SOON_EXPIRING_MEDICINES = {14, 21, 23}       # ORS, Losartan, Folic Acid: expire within 30 days
LOW_STOCK_TARGETS = {25: 7, 26: 4, 27: 0}    # medicine index -> quantity it should end with
SUPPLIERS = ['HealthCo Supplies', 'MediSource', 'VitaPlus', 'CarePharma', 'Zenith Medical']

SYMPTOMS = ['Fever and cough', 'Chest pain', 'Headache and dizziness', 'Abdominal pain', 'Joint pain', 'Skin rash',
            'Shortness of breath', 'Sore throat', 'Back pain', 'Fatigue', 'Nausea and vomiting', 'Ear pain']
DIAGNOSES = ['Viral infection', 'Hypertension', 'Migraine', 'Gastritis', 'Arthritis', 'Allergic dermatitis',
             'Asthma', 'Tonsillitis', 'Lumbar strain', 'Anemia', 'Gastroenteritis', 'Otitis media']
TREATMENTS = ['Rest and fluids', 'Medication and follow-up', 'Dietary changes and medication', 'Physiotherapy',
              'Lifestyle advice', 'Medication for 5 days']
DOSAGES = ['1 tablet', '2 tablets', '1 capsule', '5 ml', '10 ml', '1 sachet', '1 application']
FREQUENCIES = ['once a day', 'twice a day', '3 times a day', 'at night']
DURATIONS = ['3 days', '5 days', '7 days', '10 days', '14 days']
INSTRUCTIONS = ['After meals', 'Before meals', 'With plenty of water', '']

ADMISSION_REASONS = ['Pneumonia', 'Fracture repair', 'Appendicitis', 'Observation', 'Cardiac monitoring',
                     'Dehydration', 'Post-surgery recovery', 'Severe infection', 'Diabetic complication']
EMERGENCY_REASONS = ['Chest pain', 'Road accident', 'Severe bleeding', 'Difficulty breathing', 'Fall with head injury',
                     'Allergic reaction', 'High fever', 'Burn injury', 'Suspected fracture', 'Seizure']
WALK_IN_NAMES = ['Unknown man', 'Unknown woman', 'Unknown child', 'Unregistered patient']

from .constants import BED_RATES  # noqa: E402,F401  (daily room rates now live with the other shared values)

DEMO_USERS = ['admin', 'drsmith', 'reception1', 'pharma1', 'patient1', 'olduser']

# (username, password, role): shown on the login page only while DEBUG is on, and created by seed_demo
DEMO_LOGINS = [
    ('admin', 'admin123', 'Admin'),
    ('drsmith', 'doc123', 'Doctor'),
    ('reception1', 'rec123', 'Receptionist'),
    ('pharma1', 'pharm123', 'Pharmacist'),
    ('patient1', 'pat123', 'Patient'),
]
