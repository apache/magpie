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

# Workload layer: everything CI manages (storage that receives published
# content, CDN, the identities workflows use to publish). The apply job
# applies it from the saved plan, after approval in the apply environment.
# Credentials come from the job's OIDC login, never from a key.

provider "aws" {
  region = var.aws_region
}

variable "aws_region" {
  description = "Default region of the workload's resources."
  type        = string
}

# Declare the workload's resources here, and grant the apply role exactly the
# actions they need through apply_workload_policy_json in the access layer.
