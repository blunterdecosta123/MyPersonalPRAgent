import httpx

from app.core.config import settings


class GitHubClient:
    BASE_URL = "https://api.github.com"

    def __init__(self):
        self.headers = {
            "Authorization": f"Bearer {settings.GITHUB_TOKEN}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    async def get(self, endpoint: str, params=None):

        async with httpx.AsyncClient(timeout=30, headers=self.headers) as client:
            response = await client.get(f"{self.BASE_URL}/{endpoint}", params=params)

            response.raise_for_status()

            return response.json()

    async def get_repository(self, owner, repo):

        return await self.get(f"repos/{owner}/{repo}")

    async def get_default_branch_tree(self, owner, repo, branch):

        branch_data = await self.get(f"repos/{owner}/{repo}/branches/{branch}")

        sha = branch_data["commit"]["commit"]["tree"]["sha"]

        return await self.get(f"repos/{owner}/{repo}/git/trees/{sha}", params={"recursive": "1"})

    async def get_commits(self, owner, repo):

        commits = []
        page = 1

        while True:
            data = await self.get(
                f"repos/{owner}/{repo}/commits", params={"per_page": 100, "page": page}
            )

            if not data:
                break

            commits.extend(data)

            if len(data) < 100:
                break

            page += 1

        return commits

    async def get_file_content(self, owner, repo, path):

        async with httpx.AsyncClient(timeout=30, headers=self.headers) as client:
            response = await client.get(f"{self.BASE_URL}/repos/{owner}/{repo}/contents/{path}")

            response.raise_for_status()

            data = response.json()

            import base64

            return base64.b64decode(data["content"]).decode("utf-8", errors="replace")

    async def get_file_content_at_ref(self, owner, repo, path, ref):
        data = await self.get(f"repos/{owner}/{repo}/contents/{path}", params={"ref": ref})
        if data.get("type") != "file" or "content" not in data:
            return None
        import base64

        return base64.b64decode(data["content"]).decode("utf-8", errors="replace")

    async def compare_commits(self, owner, repo, before, after):
        return await self.get(f"repos/{owner}/{repo}/compare/{before}...{after}")

    async def get_changed_files_between(self, owner, repo, before, after):
        """Collect final file statuses across every paginated commit in a push."""
        changed = {}
        page = 1
        while True:
            comparison = await self.get(
                f"repos/{owner}/{repo}/compare/{before}...{after}",
                params={"per_page": 100, "page": page},
            )
            commits = comparison.get("commits", [])
            for commit in commits:
                details = await self.get_commit_details(owner, repo, commit["sha"])
                for file in details.get("files", []):
                    path = file.get("filename", "")
                    previous = file.get("previous_filename")
                    if path.endswith(".java"):
                        changed[path] = file.get("status")
                    if previous and previous.endswith(".java"):
                        changed[previous] = "removed"
            if len(commits) < 100:
                break
            page += 1
        return changed

    async def get_commit_details(self, owner, repo, sha):
        return await self.get(f"repos/{owner}/{repo}/commits/{sha}")
