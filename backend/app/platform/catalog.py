"""DEMO catalogue for the Techsnap-inspired website. Invented content for a hackathon prototype:
it is NOT Techsnap's real course list, prices, jobs or events."""
from __future__ import annotations

DEMO_NOTICE = "Demo content for a prototype inspired by Techsnap. Not Techsnap's real catalogue."

_MODULES = {
    "web": ["HTML, CSS and the browser", "JavaScript essentials", "React and component design", "APIs, databases and deployment"],
    "dsa": ["Complexity and arrays", "Linked lists, stacks, queues", "Trees and graphs", "Dynamic programming and patterns"],
    "py": ["Python fundamentals", "Data structures in Python", "Files, APIs and automation", "Mini projects"],
    "ai": ["ML foundations", "Neural networks", "LLMs and prompting", "Building AI products"],
    "data": ["SQL foundations", "Data cleaning with Python", "Dashboards and storytelling", "Capstone analysis"],
    "cloud": ["Linux and networking", "Docker and containers", "CI/CD pipelines", "Cloud deployment"],
}


def _course(code, title, tagline, level, weeks, price, rating, learners, tags, track, instructor, roadmap):
    modules = []
    n = 0
    for mi, mt in enumerate(_MODULES[track], 1):
        lessons = []
        for li in range(1, 4):
            n += 1
            lessons.append({"id": f"{code}-L{n}", "title": f"{mt.split(' ')[0]} {li}: {['Getting started', 'Hands-on practice', 'Build and review'][li - 1]}",
                            "minutes": 8 + (n * 3) % 17, "preview": n == 1})
        modules.append({"title": mt, "lessons": lessons})
    return {"code": code, "title": title, "tagline": tagline, "level": level, "weeks": weeks, "price_inr": price, "rating": rating,
            "learners": learners, "tags": tags, "instructor": instructor, "roadmap": roadmap, "modules": modules,
            "lesson_count": n, "demo": True}


COURSES = [
    _course("FULLSTACK-101", "Full-Stack Web Development", "Build and ship real web apps with React, APIs and databases.", "Beginner", 16, 4999, 4.7, 18420, ["web", "react", "javascript"], "web", "Demo Instructor A", "full-stack"),
    _course("DSA-201", "Data Structures & Algorithms for Interviews", "Pattern-based DSA prep with weekly mock tests.", "Intermediate", 12, 2999, 4.8, 22110, ["dsa", "interviews"], "dsa", "Demo Instructor B", "software-engineer"),
    _course("PYTHON-101", "Python for Beginners", "Learn Python by building small automations and tools.", "Beginner", 6, 0, 4.6, 40210, ["python", "free"], "py", "Demo Instructor C", "data-analyst"),
    _course("AIML-301", "Applied AI & LLM Engineering", "From ML basics to shipping LLM-powered products.", "Advanced", 14, 6999, 4.7, 9320, ["ai", "llm"], "ai", "Demo Instructor D", "ai-engineer"),
    _course("DATA-110", "Data Analytics with SQL & Python", "Turn raw data into dashboards and decisions.", "Beginner", 10, 3499, 4.5, 12880, ["sql", "analytics"], "data", "Demo Instructor E", "data-analyst"),
    _course("CLOUD-210", "DevOps & Cloud Fundamentals", "Containers, CI/CD and cloud deployment for freshers.", "Intermediate", 9, 3999, 4.4, 7120, ["devops", "docker"], "cloud", "Demo Instructor F", "devops-engineer"),
    _course("REACT-220", "React Mastery", "Hooks, state, performance and testing in modern React.", "Intermediate", 7, 2499, 4.6, 15400, ["react", "frontend"], "web", "Demo Instructor A", "full-stack"),
    _course("JAVA-150", "Java & Spring Foundations", "Core Java, OOP and building REST APIs with Spring.", "Beginner", 12, 3299, 4.3, 8650, ["java", "backend"], "py", "Demo Instructor G", "software-engineer"),
]
COURSE_BY_CODE = {c["code"]: c for c in COURSES}
LESSON_INDEX = {l["id"]: (c["code"], l) for c in COURSES for m in c["modules"] for l in m["lessons"]}

ROADMAPS = [
    {"slug": "full-stack", "title": "Full-Stack Developer", "blurb": "From HTML to deployed production apps.", "months": 8,
     "steps": ["Web fundamentals (HTML/CSS)", "JavaScript and the DOM", "React and state management", "Node/Python APIs", "Databases and SQL", "Auth, testing and deployment", "Portfolio projects", "Interview preparation"], "courses": ["FULLSTACK-101", "REACT-220"]},
    {"slug": "software-engineer", "title": "Software Engineer", "blurb": "Strong fundamentals for product-company interviews.", "months": 9,
     "steps": ["A programming language in depth", "Data structures", "Algorithms and patterns", "System design basics", "OOP and design principles", "Projects", "Mock interviews", "Offers and negotiation"], "courses": ["DSA-201", "JAVA-150"]},
    {"slug": "data-analyst", "title": "Data Analyst", "blurb": "Analyse, visualise and communicate with data.", "months": 6,
     "steps": ["Excel and statistics", "SQL", "Python for data", "Dashboards", "Case studies", "Portfolio"], "courses": ["PYTHON-101", "DATA-110"]},
    {"slug": "ai-engineer", "title": "AI Engineer", "blurb": "Build products on top of machine-learning and LLMs.", "months": 10,
     "steps": ["Python and maths", "Machine learning", "Deep learning", "LLMs and retrieval", "Evaluation and safety", "Deployment", "Capstone"], "courses": ["PYTHON-101", "AIML-301"]},
    {"slug": "devops-engineer", "title": "DevOps Engineer", "blurb": "Automate, ship and operate software reliably.", "months": 7,
     "steps": ["Linux and shell", "Networking", "Docker", "CI/CD", "Cloud basics", "Monitoring", "Projects"], "courses": ["CLOUD-210"]},
    {"slug": "frontend-developer", "title": "Frontend Developer", "blurb": "Craft fast, accessible, beautiful interfaces.", "months": 5,
     "steps": ["HTML/CSS mastery", "JavaScript", "React", "Accessibility and performance", "Testing", "Portfolio"], "courses": ["REACT-220", "FULLSTACK-101"]},
]

TESTS = [
    {"code": "JS-BASICS", "title": "JavaScript Basics", "minutes": 10, "level": "Beginner", "questions": [
        {"q": "Which keyword declares a block-scoped variable that can be reassigned?", "options": ["var", "let", "const", "static"], "answer": 1},
        {"q": "What does `typeof null` return?", "options": ["'null'", "'undefined'", "'object'", "'number'"], "answer": 2},
        {"q": "Which method adds an item to the end of an array?", "options": ["push", "pop", "shift", "concat"], "answer": 0},
        {"q": "What is the output of `[1,2,3].map(x => x * 2)`?", "options": ["[1,2,3]", "[2,4,6]", "6", "undefined"], "answer": 1},
        {"q": "Which operator checks value AND type equality?", "options": ["==", "=", "===", "!="], "answer": 2},
        {"q": "What does JSON.parse do?", "options": ["Object to string", "String to object", "Sorts keys", "Validates HTML"], "answer": 1}]},
    {"code": "DSA-ARRAYS", "title": "DSA: Arrays & Hashing", "minutes": 12, "level": "Intermediate", "questions": [
        {"q": "Average time to look up a key in a hash map?", "options": ["O(1)", "O(log n)", "O(n)", "O(n log n)"], "answer": 0},
        {"q": "Two-sum with a hash map runs in?", "options": ["O(n^2)", "O(n)", "O(log n)", "O(1)"], "answer": 1},
        {"q": "Best-case time of binary search?", "options": ["O(n)", "O(log n)", "O(1)", "O(n^2)"], "answer": 2},
        {"q": "Which structure gives LIFO order?", "options": ["Queue", "Stack", "Heap", "Graph"], "answer": 1},
        {"q": "Sorting an array of n numbers (comparison sort) best general bound?", "options": ["O(n)", "O(n log n)", "O(n^2)", "O(log n)"], "answer": 1},
        {"q": "Space used by an in-place reverse of an array?", "options": ["O(n)", "O(log n)", "O(1)", "O(n^2)"], "answer": 2}]},
    {"code": "SQL-CORE", "title": "SQL Core", "minutes": 10, "level": "Beginner", "questions": [
        {"q": "Which clause filters rows BEFORE grouping?", "options": ["HAVING", "WHERE", "ORDER BY", "LIMIT"], "answer": 1},
        {"q": "Which join keeps all rows from the left table?", "options": ["INNER", "LEFT", "CROSS", "SELF"], "answer": 1},
        {"q": "What does COUNT(*) count?", "options": ["Non-null values", "Rows", "Distinct values", "Columns"], "answer": 1},
        {"q": "Which keyword removes duplicates?", "options": ["UNIQUE", "DISTINCT", "ONLY", "SINGLE"], "answer": 1},
        {"q": "Primary keys must be?", "options": ["Nullable", "Unique and not null", "Text only", "Indexed twice"], "answer": 1}]},
    {"code": "PY-BASICS", "title": "Python Basics", "minutes": 8, "level": "Beginner", "questions": [
        {"q": "Which of these is immutable?", "options": ["list", "dict", "tuple", "set"], "answer": 2},
        {"q": "What does `len('abc')` return?", "options": ["2", "3", "4", "'abc'"], "answer": 1},
        {"q": "How do you start a function definition?", "options": ["func", "def", "function", "lambda only"], "answer": 1},
        {"q": "Which creates a list comprehension?", "options": ["[x for x in y]", "{x in y}", "(x for)", "list[x]"], "answer": 0},
        {"q": "`range(3)` yields?", "options": ["1,2,3", "0,1,2", "0,1,2,3", "3"], "answer": 1}]},
]
TEST_BY_CODE = {t["code"]: t for t in TESTS}

INTERVIEW_TOPICS = {
    "javascript": [("Explain closures with an example.", ["function remembers its lexical scope", "example such as a counter", "use cases: privacy/callbacks"]),
                   ("What is the event loop?", ["call stack", "task/microtask queues", "non-blocking async"]),
                   ("Difference between let, const and var?", ["scope: block vs function", "reassignment", "hoisting / temporal dead zone"])],
    "dsa": [("How would you detect a cycle in a linked list?", ["Floyd's tortoise and hare", "two pointers", "O(1) space, O(n) time"]),
            ("Explain how a hash map handles collisions.", ["chaining or open addressing", "load factor and resizing", "average O(1) lookups"]),
            ("When would you choose BFS over DFS?", ["shortest path in unweighted graphs", "level order", "memory trade-offs"])],
    "system-design": [("Design a URL shortener.", ["requirements and scale estimate", "id generation / hashing", "storage and caching", "redirect latency, analytics"]),
                      ("How do you scale a read-heavy service?", ["caching", "read replicas", "CDN", "sharding when needed"])],
    "hr": [("Tell me about yourself.", ["present role/skills", "relevant projects", "why this role"]),
           ("Describe a time you handled a conflict in a team.", ["situation and task", "specific action", "measurable result", "what you learned"])],
    "sql": [("What is the difference between WHERE and HAVING?", ["row filter vs group filter", "aggregation order", "example"]),
            ("Explain indexes and their trade-offs.", ["speed up reads", "slower writes", "storage cost", "choose by query patterns"])],
    "react": [("When does a React component re-render?", ["state/prop change", "parent render", "memoization options"]),
              ("Controlled vs uncontrolled inputs?", ["value owned by React state", "refs for uncontrolled", "trade-offs"])],
}

EVENTS = [
    {"id": "ev-hack-1", "type": "Hackathon", "title": "Techsnap Build Sprint (demo)", "date": "2027-01-18", "mode": "Online", "prize": "₹50,000 (demo)", "blurb": "48-hour product build with mentors."},
    {"id": "ev-hack-2", "type": "Hackathon", "title": "AI for Bharat Hack (demo)", "date": "2027-02-08", "mode": "Hybrid", "prize": "₹1,00,000 (demo)", "blurb": "Build AI tools for Indian languages."},
    {"id": "ev-work-1", "type": "Workshop", "title": "Crack your first tech interview", "date": "2027-01-05", "mode": "Online", "prize": None, "blurb": "Live mock interview clinic."},
    {"id": "ev-work-2", "type": "Workshop", "title": "Git & GitHub for freshers", "date": "2027-01-12", "mode": "Online", "prize": None, "blurb": "Branching, pull requests, open source."},
    {"id": "ev-web-1", "type": "Webinar", "title": "Careers in AI engineering", "date": "2027-01-22", "mode": "Online", "prize": None, "blurb": "Panel with working engineers."},
    {"id": "ev-meet-1", "type": "Meetup", "title": "Hyderabad student dev meetup", "date": "2027-02-14", "mode": "In person", "prize": None, "blurb": "Lightning talks and networking."},
]

JOBS = [
    {"id": f"job-{i}", **j} for i, j in enumerate([
        {"title": "Frontend Developer Intern", "company": "Demo Labs", "type": "Internship", "location": "Remote", "stipend": "₹20,000/mo", "skills": ["React", "JavaScript"], "posted": "2d ago"},
        {"title": "Software Engineer (Fresher)", "company": "Sample Systems", "type": "Full-time", "location": "Hyderabad", "stipend": "₹6–8 LPA", "skills": ["DSA", "Java"], "posted": "3d ago"},
        {"title": "Data Analyst Intern", "company": "Example Analytics", "type": "Internship", "location": "Bengaluru", "stipend": "₹15,000/mo", "skills": ["SQL", "Python"], "posted": "1w ago"},
        {"title": "Backend Developer", "company": "Demo Cloudworks", "type": "Full-time", "location": "Pune", "stipend": "₹7–10 LPA", "skills": ["Python", "FastAPI", "PostgreSQL"], "posted": "5d ago"},
        {"title": "AI Engineer Intern", "company": "Prototype AI", "type": "Internship", "location": "Remote", "stipend": "₹25,000/mo", "skills": ["Python", "LLMs"], "posted": "1d ago"},
        {"title": "DevOps Trainee", "company": "Sample Infra", "type": "Full-time", "location": "Chennai", "stipend": "₹5–6 LPA", "skills": ["Docker", "Linux"], "posted": "4d ago"},
        {"title": "QA Automation Intern", "company": "Demo Quality", "type": "Internship", "location": "Remote", "stipend": "₹12,000/mo", "skills": ["Playwright", "JavaScript"], "posted": "6d ago"},
        {"title": "Full-Stack Developer", "company": "Example Commerce", "type": "Full-time", "location": "Mumbai", "stipend": "₹8–12 LPA", "skills": ["React", "Node.js"], "posted": "2d ago"},
        {"title": "Product Analyst", "company": "Demo Fintech", "type": "Full-time", "location": "Bengaluru", "stipend": "₹9–12 LPA", "skills": ["SQL", "Analytics"], "posted": "1w ago"},
        {"title": "Open-source Contributor Program", "company": "Sample Foundation", "type": "Internship", "location": "Remote", "stipend": "Stipend (demo)", "skills": ["Git", "Any language"], "posted": "Today"},
    ])
]
