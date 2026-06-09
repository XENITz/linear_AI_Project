import os
import requests
from dotenv import load_dotenv

load_dotenv()


class LinearClient:
    def __init__(self):
        self.api_key = os.getenv("LINEAR_API_KEY")
        self.team_id = os.getenv("LINEAR_TEAM_ID")
        if not self.api_key:
            raise ValueError("LINEAR_API_KEY environment variable is not set")
        if not self.team_id:
            raise ValueError("LINEAR_TEAM_ID environment variable is not set")
        self.url = "https://api.linear.app/graphql"
        self.headers = {
            "Authorization": self.api_key,
            "Content-Type": "application/json",
        }

    def _execute(self, query: str, variables: dict | None = None) -> dict:
        payload = {"query": query, "variables": variables or {}}
        response = requests.post(self.url, json=payload, headers=self.headers)
        data = response.json()
        if "errors" in data:
            error_details = data["errors"]
            err_str = str(error_details)
            if "teamIds" in err_str and "could not be found" in err_str:
                raise Exception(
                    f"Team ID '{self.team_id}' not found in your Linear workspace. "
                    f"Use GET /api/linear/teams to list your teams, then update LINEAR_TEAM_ID in .env"
                )
            if "description must be shorter" in err_str:
                raise Exception(f"Linear API validation error: {error_details}")
            raise Exception(f"Linear API error: {error_details}")
        return data.get("data", {})

    def create_project(self, name: str, description: str) -> dict:
        mutation = """
        mutation($input: ProjectCreateInput!) {
            projectCreate(input: $input) {
                project { id name url }
            }
        }
        """
        description = (description or "")[:255]
        variables = {
            "input": {
                "name": name,
                "teamIds": [self.team_id],
                "description": description,
            }
        }
        result = self._execute(mutation, variables)
        return result["projectCreate"]["project"]

    def create_milestone(
        self, project_id: str, name: str, target_date: str | None = None
    ) -> dict:
        mutation = """
        mutation($input: ProjectMilestoneCreateInput!) {
            projectMilestoneCreate(input: $input) {
                projectMilestone { id name }
            }
        }
        """
        input_data: dict = {"projectId": project_id, "name": name}
        if target_date:
            input_data["targetDate"] = target_date
        variables = {"input": input_data}
        result = self._execute(mutation, variables)
        return result["projectMilestoneCreate"]["projectMilestone"]

    def create_issue(
        self,
        title: str,
        description: str,
        project_id: str,
        milestone_id: str | None = None,
        priority: int = 0,
    ) -> dict:
        mutation = """
        mutation($input: IssueCreateInput!) {
            issueCreate(input: $input) {
                issue { id title identifier url }
            }
        }
        """
        input_data: dict = {
            "title": title,
            "description": (description or "")[:2000],
            "teamId": self.team_id,
            "projectId": project_id,
            "priority": priority,
        }
        if milestone_id:
            input_data["projectMilestoneId"] = milestone_id
        variables = {"input": input_data}
        result = self._execute(mutation, variables)
        return result["issueCreate"]["issue"]

    def create_full_project(self, project_draft) -> dict:
        project = self.create_project(
            project_draft.name, project_draft.description
        )

        milestones_created = []
        issues_created = []

        for milestone_draft in project_draft.milestones:
            milestone = self.create_milestone(
                project["id"],
                milestone_draft.name,
                milestone_draft.target_date,
            )
            milestones_created.append(milestone)

            for issue_draft in milestone_draft.issues:
                issue = self.create_issue(
                    issue_draft.title,
                    issue_draft.description,
                    project["id"],
                    milestone["id"],
                    issue_draft.priority,
                )
                issues_created.append(issue)

        return {
            "project": project,
            "milestones": milestones_created,
            "issues": issues_created,
        }