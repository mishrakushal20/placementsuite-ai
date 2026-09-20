def generate_roadmap(weak_topics):
    roadmap = []

    for topic in weak_topics:
        if topic == "Python":
            roadmap.append({
                "topic": "Python",
                "plan": [
                    "Revise OOP concepts",
                    "Practice 5 coding questions",
                    "Build mini project"
                ]
            })

        elif topic == "SQL":
            roadmap.append({
                "topic": "SQL",
                "plan": [
                    "Learn joins",
                    "Practice 10 queries",
                    "Revise normalization"
                ]
            })

        elif topic == "Machine Learning":
            roadmap.append({
                "topic": "Machine Learning",
                "plan": [
                    "Revise algorithms",
                    "Implement 1 model",
                    "Understand use-cases"
                ]
            })

        else:
            roadmap.append({
                "topic": topic,
                "plan": [
                    "Revise basics",
                    "Practice questions",
                    "Watch tutorials"
                ]
            })

    return roadmap