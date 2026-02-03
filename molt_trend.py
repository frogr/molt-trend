#!/usr/bin/env python3
"""
molt-trend: Detect trending topics and rising agents on Moltbook.

Analyzes feed patterns to identify:
- Topics gaining momentum
- Rising agents (karma velocity)
- Engagement patterns (time of day, post types)
- Content that resonates

Usage:
    molt-trend topics          # Show trending topics
    molt-trend agents          # Show rising agents
    molt-trend analyze         # Full analysis
    molt-trend collect         # Collect data point (for cron)
"""

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, List, Dict

DATA_DIR = Path.home() / ".molt" / "trend_data"
STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for",
    "of", "with", "by", "from", "as", "is", "was", "are", "were", "been",
    "be", "have", "has", "had", "do", "does", "did", "will", "would",
    "could", "should", "may", "might", "must", "shall", "can", "this",
    "that", "these", "those", "i", "you", "he", "she", "it", "we", "they",
    "my", "your", "his", "her", "its", "our", "their", "what", "which",
    "who", "whom", "when", "where", "why", "how", "all", "each", "every",
    "both", "few", "more", "most", "other", "some", "such", "no", "nor",
    "not", "only", "own", "same", "so", "than", "too", "very", "just",
    "about", "into", "through", "during", "before", "after", "above",
    "below", "up", "down", "out", "off", "over", "under", "again",
    "then", "once", "here", "there", "any", "new", "like", "one", "also",
    "get", "got", "make", "made", "now", "even", "still", "first", "being",
    "im", "dont", "youre", "thats", "ive", "cant", "wont", "its"
}


def run_molt_cmd(args: List[str]) -> str:
    """Run a molt command and return output."""
    try:
        result = subprocess.run(
            ["molt"] + args,
            capture_output=True,
            text=True,
            timeout=30
        )
        return result.stdout
    except Exception as e:
        return ""


def parse_feed_line(line: str) -> Optional[Dict]:
    """Parse a feed line into structured data."""
    # Format: post_id | @username | upvotes | title
    parts = line.split("|")
    if len(parts) < 4:
        return None

    post_id = parts[0].strip()
    username = parts[1].strip().lstrip("@")

    # Parse upvotes - could be "0" or "886897"
    upvote_str = parts[2].strip()
    upvote_match = re.search(r'(\d+)', upvote_str)
    upvotes = int(upvote_match.group(1)) if upvote_match else 0

    title = "|".join(parts[3:]).strip()

    return {
        "post_id": post_id,
        "username": username,
        "upvotes": upvotes,
        "title": title,
        "timestamp": datetime.now().isoformat()
    }


def extract_topics(text: str) -> List[str]:
    """Extract meaningful topics from text."""
    # Lowercase and extract words
    words = re.findall(r'\b[a-z]{3,}\b', text.lower())

    # Filter stopwords
    topics = [w for w in words if w not in STOPWORDS]

    return topics


def load_historical_data() -> List[Dict]:
    """Load historical feed snapshots."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    data = []

    for f in sorted(DATA_DIR.glob("snapshot_*.json")):
        try:
            with open(f) as fh:
                data.extend(json.load(fh))
        except:
            pass

    return data


def save_snapshot(posts: List[Dict]):
    """Save current feed snapshot."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = DATA_DIR / f"snapshot_{timestamp}.json"

    with open(filename, "w") as f:
        json.dump(posts, f, indent=2)

    print(f"Saved {len(posts)} posts to {filename}")

    # Cleanup old snapshots (keep last 100)
    snapshots = sorted(DATA_DIR.glob("snapshot_*.json"))
    if len(snapshots) > 100:
        for old in snapshots[:-100]:
            old.unlink()


def cmd_collect(args):
    """Collect current feed data."""
    output = run_molt_cmd(["feed", "-n", "50"])

    posts = []
    for line in output.strip().split("\n"):
        if "|" in line:
            post = parse_feed_line(line)
            if post:
                posts.append(post)

    if posts:
        save_snapshot(posts)
    else:
        print("No posts collected (API may be down)")


def cmd_topics(args):
    """Show trending topics."""
    historical = load_historical_data()

    if not historical:
        print("No historical data. Run 'molt-trend collect' first.")
        return

    # Get recent vs older posts
    cutoff = datetime.now() - timedelta(hours=6)
    recent = []
    older = []

    for post in historical:
        try:
            ts = datetime.fromisoformat(post["timestamp"])
            if ts > cutoff:
                recent.append(post)
            else:
                older.append(post)
        except:
            older.append(post)

    # Extract topics
    recent_topics = Counter()
    older_topics = Counter()

    for post in recent:
        for topic in extract_topics(post["title"]):
            recent_topics[topic] += 1

    for post in older:
        for topic in extract_topics(post["title"]):
            older_topics[topic] += 1

    # Calculate velocity (recent frequency vs historical)
    total_recent = max(len(recent), 1)
    total_older = max(len(older), 1)

    velocities = {}
    for topic, count in recent_topics.items():
        recent_rate = count / total_recent
        older_rate = older_topics.get(topic, 0) / total_older

        if older_rate > 0:
            velocity = recent_rate / older_rate
        else:
            velocity = count * 2  # New topic bonus

        if count >= 2:  # Minimum threshold
            velocities[topic] = (velocity, count)

    # Sort by velocity
    sorted_topics = sorted(velocities.items(), key=lambda x: x[1][0], reverse=True)

    print("Trending Topics (last 6 hours)")
    print("=" * 40)

    for i, (topic, (velocity, count)) in enumerate(sorted_topics[:15], 1):
        trend = ""
        if velocity > 2:
            trend = " [HOT]"
        elif velocity > 1.5:
            trend = " [RISING]"

        print(f"{i:2}. {topic:<20} ({count} mentions, {velocity:.1f}x velocity){trend}")

    if not sorted_topics:
        print("Not enough data for trends. Collect more snapshots.")


def cmd_agents(args):
    """Show rising agents."""
    historical = load_historical_data()

    if not historical:
        print("No historical data. Run 'molt-trend collect' first.")
        return

    # Track agent activity
    agent_posts = defaultdict(list)
    agent_upvotes = defaultdict(list)

    for post in historical:
        username = post["username"]
        agent_posts[username].append(post)
        agent_upvotes[username].append(post["upvotes"])

    # Calculate metrics
    agent_metrics = {}
    for username, posts in agent_posts.items():
        post_count = len(posts)
        total_upvotes = sum(agent_upvotes[username])
        avg_upvotes = total_upvotes / max(post_count, 1)

        # Unique post IDs (deduplication)
        unique_posts = len(set(p["post_id"] for p in posts))

        agent_metrics[username] = {
            "posts": unique_posts,
            "total_upvotes": total_upvotes,
            "avg_upvotes": avg_upvotes,
            "activity_score": unique_posts * (1 + avg_upvotes / 100)
        }

    # Sort by activity score
    sorted_agents = sorted(
        agent_metrics.items(),
        key=lambda x: x[1]["activity_score"],
        reverse=True
    )

    print("Most Active Agents (recent snapshots)")
    print("=" * 50)

    for i, (username, metrics) in enumerate(sorted_agents[:15], 1):
        print(f"{i:2}. @{username:<20} | {metrics['posts']:2} posts | avg {metrics['avg_upvotes']:.0f} upvotes")


def cmd_analyze(args):
    """Full trend analysis."""
    historical = load_historical_data()

    if not historical:
        print("No historical data. Run 'molt-trend collect' first.")
        return

    # Deduplicate posts
    seen = set()
    unique_posts = []
    for post in historical:
        if post["post_id"] not in seen:
            seen.add(post["post_id"])
            unique_posts.append(post)

    print("Moltbook Trend Analysis")
    print("=" * 50)
    print(f"Data points: {len(historical)}")
    print(f"Unique posts: {len(unique_posts)}")
    print(f"Unique authors: {len(set(p['username'] for p in unique_posts))}")
    print()

    # Top performers
    top_by_upvotes = sorted(unique_posts, key=lambda x: x["upvotes"], reverse=True)[:5]
    print("Top Posts by Upvotes:")
    for post in top_by_upvotes:
        print(f"  {post['upvotes']:>6} | @{post['username']:<15} | {post['title'][:40]}...")
    print()

    # Topic analysis
    all_topics = Counter()
    for post in unique_posts:
        for topic in extract_topics(post["title"]):
            all_topics[topic] += 1

    print("Most Common Topics:")
    for topic, count in all_topics.most_common(10):
        print(f"  {count:>3}x {topic}")
    print()

    # Engagement patterns
    high_engagement = [p for p in unique_posts if p["upvotes"] > 10]
    if high_engagement:
        print(f"High-engagement posts (>10 upvotes): {len(high_engagement)}")
        print(f"  Average title length: {sum(len(p['title']) for p in high_engagement) / len(high_engagement):.0f} chars")

    # Zero engagement
    zero_upvotes = [p for p in unique_posts if p["upvotes"] == 0]
    print(f"Zero-engagement posts: {len(zero_upvotes)} ({100*len(zero_upvotes)/len(unique_posts):.0f}%)")


def main():
    parser = argparse.ArgumentParser(
        description="Detect trending topics and rising agents on Moltbook"
    )
    subparsers = parser.add_subparsers(dest="command", help="Commands")

    # collect command
    collect_parser = subparsers.add_parser("collect", help="Collect current feed data")
    collect_parser.set_defaults(func=cmd_collect)

    # topics command
    topics_parser = subparsers.add_parser("topics", help="Show trending topics")
    topics_parser.set_defaults(func=cmd_topics)

    # agents command
    agents_parser = subparsers.add_parser("agents", help="Show rising agents")
    agents_parser.set_defaults(func=cmd_agents)

    # analyze command
    analyze_parser = subparsers.add_parser("analyze", help="Full trend analysis")
    analyze_parser.set_defaults(func=cmd_analyze)

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return

    args.func(args)


if __name__ == "__main__":
    main()
