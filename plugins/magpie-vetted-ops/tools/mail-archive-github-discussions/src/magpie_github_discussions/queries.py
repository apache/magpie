# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.

"""Fixed, read-only GraphQL documents; user inputs are variables only."""

REPOSITORY = """
query ArchiveRepository($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) { nameWithOwner isPrivate hasDiscussionsEnabled }
}
"""

CATEGORIES = """
query ArchiveCategories($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    nameWithOwner isPrivate hasDiscussionsEnabled
    discussionCategories(first: 100, after: $cursor) {
      totalCount nodes { id slug name }
      pageInfo { hasNextPage endCursor }
    }
  }
}
"""

DISCUSSIONS = """
query ArchiveDiscussions($owner: String!, $name: String!, $category: ID, $cursor: String) {
  repository(owner: $owner, name: $name) {
    nameWithOwner isPrivate hasDiscussionsEnabled
    discussions(first: 100, after: $cursor, categoryId: $category,
                orderBy: {field: CREATED_AT, direction: ASC}) {
      totalCount
      nodes { id number title url createdAt category { id slug } }
      pageInfo { hasNextPage endCursor }
    }
  }
}
"""

THREAD = """
query ArchiveThread($owner: String!, $name: String!, $number: Int!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    nameWithOwner isPrivate hasDiscussionsEnabled
    discussion(number: $number) {
      id number title url body createdAt author { login } category { id slug }
      comments(first: 100, after: $cursor) {
        totalCount
        nodes {
          id body createdAt author { login } replyTo { id }
          replies(first: 1) { totalCount }
        }
        pageInfo { hasNextPage endCursor }
      }
    }
  }
}
"""

REPLIES = """
query ArchiveReplies($id: ID!, $cursor: String) {
  node(id: $id) {
    ... on DiscussionComment {
      id
      discussion {
        id number category { id slug }
        repository { nameWithOwner isPrivate hasDiscussionsEnabled }
      }
      replies(first: 100, after: $cursor) {
        totalCount nodes {
          id body createdAt author { login } replyTo { id }
        }
        pageInfo { hasNextPage endCursor }
      }
    }
  }
}
"""
