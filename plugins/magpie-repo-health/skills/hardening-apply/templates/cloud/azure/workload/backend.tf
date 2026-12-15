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

# State in the workload container the access layer created. The plan job
# reads it with -lock=false (the plan identity cannot take a blob lease); the
# apply job takes the lease and writes the state. Both log in through OIDC
# (ARM_USE_OIDC and the ARM_* variables of the workflow).

terraform {
  backend "azurerm" {
    use_oidc         = true
    use_azuread_auth = true
  }
}
