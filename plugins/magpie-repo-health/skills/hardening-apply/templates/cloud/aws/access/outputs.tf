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

# Values for the GitHub environments: AWS_PLAN_ROLE_ARN as a variable of the
# plan environment, AWS_APPLY_ROLE_ARN of the apply environment, AWS_REGION in
# both. None of them is a secret.

output "plan_role_arn" {
  value = aws_iam_role.ci["plan"].arn
}

output "apply_role_arn" {
  value = aws_iam_role.ci["apply"].arn
}

output "state_bucket" {
  value = aws_s3_bucket.state.id
}

output "state_kms_key_arn" {
  value = aws_kms_key.state.arn
}
